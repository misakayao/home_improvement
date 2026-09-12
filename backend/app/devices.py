"""Explicit administrator commands; no model-generated service names or targets."""
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx


def is_command(text):
    text = text.strip()
    return text not in ('开启提醒', '关闭提醒') and text.startswith(('设备列表', '设备状态', '打开', '关闭', '开启', '关掉'))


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
