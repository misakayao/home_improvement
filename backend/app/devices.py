"""Explicit administrator commands; no model-generated service names or targets."""
import json
import hashlib
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def is_command(text):
    text = text.strip()
    return text not in ('开启提醒', '关闭提醒') and text.startswith(('设备列表', '设备状态', '打开', '关闭', '开启', '关掉'))

def all_off_command(text):
    text=re.sub(r'\s+','',text).rstrip('。！!')
    return bool(re.fullmatch(r'(?:请|帮我)?(?:(?:关闭|关掉)(?:家里(?:的)?)?(?:所有|全部)(?:的)?灯(?:光|具)?|(?:关闭|关掉)全屋(?:的)?灯(?:光|具)?|把(?:家里(?:的)?|全屋(?:的)?)?(?:所有|全部)(?:的)?灯(?:光|具)?都?(?:关闭|关掉|关了)|把家里(?:的)?灯都(?:关闭|关掉|关了))',text))

def light_snapshot(family_id,actor):
    from app.service import DomainError
    if actor.role!='admin' or not actor.active:raise DomainError('批量关灯仅限已启用的家庭管理员。')
    cfg=config(family_id);seen=set();targets=[]
    for name,entity in sorted(cfg['devices'].items()):
        if not entity.startswith('light.') or 'indicator' in entity or '指示灯' in name:continue
        if entity not in seen:targets.append({'name':name,'entity_id':entity});seen.add(entity)
    if not targets:raise DomainError('当前没有已配置的照明灯具，未执行批量关灯。')
    fingerprint=hashlib.sha256(json.dumps({'url':cfg['url'],'targets':targets},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return cfg,{'targets':targets,'fingerprint':fingerprint}

def light_client(cfg):
    from app.service import DomainError
    try:
        token=Path(cfg['token_file']).read_text().strip()
        if not token:raise ValueError()
    except (OSError,KeyError,ValueError):raise DomainError('Home Assistant 凭据文件待配置。') from None
    return httpx.Client(base_url=cfg['url'].rstrip('/')+'/',headers={'Authorization':'Bearer '+token},timeout=8,follow_redirects=False)

def light_states(client):
    r=client.get('api/states');r.raise_for_status();rows=r.json()
    if not isinstance(rows,list):raise ValueError()
    return {x['entity_id']:x['state'] for x in rows if isinstance(x,dict) and isinstance(x.get('entity_id'),str) and isinstance(x.get('state'),str)}

def prepare_all_off(family_id,actor):
    from app.service import DomainError
    cfg,snapshot=light_snapshot(family_id,actor)
    try:
        with light_client(cfg) as client:states=light_states(client)
    except (httpx.HTTPError,ValueError):raise DomainError('暂时没有读到灯光状态，未发出关灯指令，请稍后重试。') from None
    targets=snapshot['targets'];on=sum(states.get(x['entity_id'])=='on' for x in targets);off=sum(states.get(x['entity_id'])=='off' for x in targets)
    summary=f'准备关闭已接入的照明灯具/灯组，共 {len(targets)} 项：当前亮着 {on} 项、已关 {off} 项、离线或状态未知 {len(targets)-on-off} 项。\n范围：'+'、'.join(x['name'] for x in targets)+'\n不包含设备指示灯和风扇。回复“确认”后执行，回复“取消”则不操作。'
    return snapshot,summary

def execute_all_off(s,family,actor,snapshot):
    from app.service import DomainError,result,audit
    cfg,current=light_snapshot(family.id,actor)
    if not snapshot or current!=snapshot:raise DomainError('灯具配置已变化，请重新发送批量关灯指令并确认。')
    targets=snapshot['targets'];attempted=False
    try:
        with light_client(cfg) as client:
            before=light_states(client)
            requested=[x['entity_id'] for x in targets if before.get(x['entity_id'])=='on']
            if requested:
                attempted=True
                client.post('api/services/light/turn_off',json={'entity_id':requested}).raise_for_status()
                after=light_states(client)
            else:after=before
    except (httpx.HTTPError,ValueError):
        kind='device_batch_uncertain' if attempted else 'device_batch_unavailable'
        audit(s,family,actor,kind,'all_lights')
        return result('关灯指令结果待核实，未自动重发；请查询灯光状态。' if attempted else '设备连接异常，未发送批量关灯指令。',kind)
    off=[x['name'] for x in targets if after.get(x['entity_id'])=='off']
    on=[x['name'] for x in targets if after.get(x['entity_id'])=='on']
    unknown=[x['name'] for x in targets if after.get(x['entity_id']) not in ('on','off')]
    kind='device_batch_completed' if not on and not unknown else 'device_batch_partial'
    audit(s,family,actor,kind,'all_lights')
    reply=f'本次检查 {len(targets)} 项照明灯具/灯组，向 {len(requested)} 项发送关灯指令。\n回读确认已关 {len(off)} 项（包含原本已关的灯）。'
    if on:reply+='\n仍亮着、尚未确认关闭：'+'、'.join(on)
    if unknown:reply+='\n离线或状态未知：'+'、'.join(unknown)
    return result(reply,kind)


def config(family_id):
    from app.service import DomainError
    try:
        root = json.loads(Path(os.getenv('DEVICE_CONFIG_FILE', '/app/devices.json')).read_text(encoding='utf-8'))
        cfg = root['families'][str(family_id)]
        url = urlsplit(cfg['url'])
        if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError()
        devices = cfg['devices']
        if not isinstance(devices, dict) or not devices:
            raise ValueError()
        for name, entity in devices.items():
            if not isinstance(name, str) or not name or not isinstance(entity, str) or not re.fullmatch(r'(light|fan)\.[a-z0-9_]+', entity):
                raise ValueError()
        return cfg
    except (OSError, ValueError, KeyError, TypeError):
        raise DomainError('设备控制待配置：请绑定本家庭的 Home Assistant 地址、凭据文件及灯具/风扇名称。') from None


def handle(s, family, actor, text):
    from app.service import DomainError, result, audit
    if actor.role != 'admin' or not actor.active:
        raise DomainError('设备控制仅限已启用的家庭管理员。')
    cfg = config(family.id)
    text = text.strip().rstrip('。！!')
    if text == '设备列表':
        return result('可控设备：' + '、'.join(cfg['devices']) + '\n语音输入示例：打开客厅灯、关闭客厅灯、设备状态客厅灯。', 'device_list')
    match = re.fullmatch(r'(设备状态|打开|关闭|开启|关掉)\s*(.+)', text)
    if not match or match[2].strip() not in cfg['devices']:
        raise DomainError('请使用设备列表中的完整名称，每次操作一个设备。')
    verb, name = match[1], match[2].strip()
    entity = cfg['devices'][name]
    desired = 'on' if verb in ('打开', '开启') else 'off'
    try:
        token = Path(cfg['token_file']).read_text().strip()
        if not token:
            raise ValueError()
    except (OSError, KeyError, ValueError, TypeError):
        raise DomainError('Home Assistant 凭据文件待配置。') from None
    attempted = False
    try:
        with httpx.Client(base_url=cfg['url'].rstrip('/') + '/', headers={'Authorization': 'Bearer ' + token},
                          timeout=8, follow_redirects=False) as client:
            def state():
                response = client.get('api/states/' + entity)
                response.raise_for_status()
                payload = response.json()
                if payload.get('entity_id') != entity or not isinstance(payload.get('state'), str):
                    raise ValueError()
                return payload['state']
            current = state()
            if verb == '设备状态':
                return result(f'{name}：{current}', 'device_state')
            if current in ('unknown', 'unavailable'):
                raise DomainError(f'{name}当前离线或状态未知，未发送控制指令。')
            if current == desired:
                return result(f'{name}已经是{desired}，未重复发送。', 'device_unchanged')
            attempted = True
            response = client.post('api/services/' + entity.split('.')[0] + '/turn_' + desired,
                                   json={'entity_id': entity})
            response.raise_for_status()
            observed = state()
        kind = 'device_completed' if observed == desired else 'device_pending'
        audit(s, family, actor, kind, entity)
        return result(f'{name}：目标{desired}，回读状态{observed}。' + ('' if observed == desired else '设备尚未确认达到目标状态，请稍后查询。'), kind)
    except (httpx.HTTPError, ValueError, TypeError, KeyError):
        kind = 'device_uncertain' if attempted else 'device_unavailable'
        audit(s, family, actor, kind, entity)
        return result('指令结果待核实，请查询设备状态；系统未自动重发。' if attempted else '设备连接异常，未发送控制指令。', kind)
