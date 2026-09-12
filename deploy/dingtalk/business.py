import os
from pathlib import Path
import requests


def allowed(data, settings):
    return (settings.get('mode') == 'business'
            and data.get('conversationId') in settings.get('allowed_conversation_ids', [])
            and data.get('senderStaffId') in settings.get('allowed_sender_ids', [])
            and data.get('msgtype') == 'text'
            and isinstance(data.get('text'), dict)
            and isinstance(data['text'].get('content'), str)
            and bool(data['text']['content'].strip()))


def candidate(data,settings):
    return (settings.get('mode')=='business'
        and data.get('conversationId') in settings.get('allowed_conversation_ids',[])
        and isinstance(data.get('senderStaffId'),str) and bool(data['senderStaffId'])
        and data.get('msgtype')=='text' and isinstance(data.get('text'),dict)
        and isinstance(data['text'].get('content'),str) and bool(data['text']['content'].strip()))

def application(data):
    text=data['text']['content'].strip()
    return text in ('申请加入','申请状态') or text.startswith('申请加入 ')

def private_admin(data,settings):
    # Private messages use dynamic backend membership, exactly like joined group members.
    # Keep the function name for compatibility with existing gateway imports.
    text=data.get('text',{}).get('content','') if isinstance(data.get('text'),dict) else ''
    return (settings.get('mode')=='business' and data.get('conversationType')=='1'
        and isinstance(data.get('senderStaffId'),str) and bool(data['senderStaffId'])
        and data.get('msgtype')=='text' and isinstance(text,str)
        and bool(text.strip()))

def member_allowed(data):
    key=Path('/run/secrets/backend_service_key').read_text().strip()
    r=requests.post(os.getenv('BACKEND_URL','http://family-os-api:8000')+'/v1/members/authorize',
        headers={'X-Service-Key':key},json={'conversation_id':data['conversationId'],'sender_id':data['senderStaffId']},timeout=(3,5),allow_redirects=False)
    r.raise_for_status()
    return r.json().get('allowed') is True

def forward(data):
    key = Path('/run/secrets/backend_service_key').read_text().strip()
    response = requests.post(os.getenv('BACKEND_URL', 'http://family-os-api:8000') + ('/v1/private-commands' if data.get('conversationType')=='1' else '/v1/commands'),
        headers={'X-Service-Key': key},
        json={'message_id': data['msgId'], 'conversation_id': data['conversationId'],
              'sender_id': data['senderStaffId'], 'text': data['text']['content'].strip()},
        timeout=(3, 40), allow_redirects=False)
    if response.status_code in (403, 422):
        return '请先在家庭群完成加入；已加入的账号请联系管理员核对成员状态或操作权限。'
    response.raise_for_status()
    reply = response.json()['reply']
    if not isinstance(reply, str) or not reply:
        raise ValueError('INVALID_BACKEND_RESPONSE')
    return reply
