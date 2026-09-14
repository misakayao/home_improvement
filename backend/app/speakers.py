"""Allowlisted read-aloud action, never XiaoAI command execution."""
import json
import re
import httpx
from app.devices import config,light_client
from app.dingtalk_push import PushError

def resolve(family_id,name=None):
    from app.service import DomainError
    cfg=config(family_id);items=cfg.get('speakers',{})
    key=name or cfg.get('default_speaker')
    if key in ('默认音箱','音箱'):key=cfg.get('default_speaker')
    if key not in items:raise DomainError('请先说“有哪些音箱”查看已接入设备，再指定播报设备。')
    item=items[key]
    if not re.fullmatch(r'notify\.[a-z0-9_]+_play_text_a_\d+_\d+',item.get('notify_entity','')) or not re.fullmatch(r'media_player\.[a-z0-9_]+',item.get('media_entity','')):
        raise DomainError('音箱播放文本接口配置无效。')
    quiet=item.get('quiet_entities',[])
    if not isinstance(quiet,list) or any(not isinstance(x,str) or not re.fullmatch(r'switch\.[a-z0-9_]+',x) for x in quiet):raise DomainError('音箱静音设置配置无效。')
    return cfg,key,item

def check(client,item):
    r=client.get('api/states');r.raise_for_status();rows=r.json()
    if not isinstance(rows,list):raise ValueError()
    states={x['entity_id']:x.get('state') for x in rows if isinstance(x,dict) and isinstance(x.get('entity_id'),str)}
    if states.get(item['media_entity']) in (None,'unknown','unavailable'):raise PushError('SPEAKER_OFFLINE')
    if item['notify_entity'] not in states or states[item['notify_entity']]=='unavailable':raise PushError('SPEAKER_OFFLINE')
    for entity in item.get('quiet_entities',[]):
        if states.get(entity)=='on':raise PushError('SPEAKER_QUIET_MODE','skipped')
        if states.get(entity)!='off':raise PushError('SPEAKER_STATE_UNKNOWN')

def broadcast(family_id,name,content,expected=None):
    from app.service import DomainError
    cfg,key,item=resolve(family_id,name)
    if expected and item['notify_entity']!=expected:raise PushError('SPEAKER_CONFIG_CHANGED')
    if not isinstance(content,str) or not content.strip() or len(content)>220:raise PushError('SPEAKER_TEXT_INVALID')
    attempted=False
    try:
        with light_client(cfg) as client:
            check(client,item)
            attempted=True
            client.post('api/services/notify/send_message',json={'entity_id':item['notify_entity'],'message':json.dumps([content],ensure_ascii=False)}).raise_for_status()
    except (httpx.HTTPError,ValueError):raise PushError('SPEAKER_DELIVERY_UNCERTAIN' if attempted else 'SPEAKER_CONNECTION_FAILED','unknown' if attempted else 'retry') from None
    return key

def perform(s,family,actor,name,args):
    from app.service import result,DomainError,audit
    if actor.role!='admin' or not actor.active:raise DomainError('音箱播报仅限已启用的家庭管理员。')
    if name=='speakers_list':
        cfg=config(family.id)
        names=list(cfg.get('speakers',{}))
        return result('已接入音箱：'+'、'.join(names)+'\n默认：'+str(cfg.get('default_speaker','未设置')) if names else '还没有接入播报音箱。','speakers_list')
    try:
        key=broadcast(family.id,args.speaker,args.content)
    except PushError as e:
        messages={'SPEAKER_QUIET_MODE':'音箱处于勿扰或睡眠模式，未播报，也未改动设置。','SPEAKER_OFFLINE':'音箱离线，未播报。','SPEAKER_STATE_UNKNOWN':'音箱状态待核实，未播报。'}
        audit(s,family,actor,'speaker_'+e.kind,'announce')
        return result(messages.get(e.code,'播报未完成或结果待核实，未自动重复播报。'),'speaker_'+e.kind)
    audit(s,family,actor,'speaker_submitted','announce')
    return result('已向'+key+'提交播报内容；接口没有提供听到声音的回执。','speaker_submitted')
