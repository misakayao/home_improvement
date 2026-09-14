import os
from pathlib import Path
import requests


def normalize_audio(data):
    """Use DingTalk's callback transcription; never download or log audio."""
    if data.get('msgtype') != 'audio':
        return data
    content = data.get('content')
    text = content.get('recognition') if isinstance(content, dict) else None
    error = None
    if not isinstance(text, str) or not text.strip():
        error = '这条语音没有识别出文字，尚未执行任何操作。请重新说一次，或用文字发送。'
    elif len(text.strip()) > 2000:
        error = '这条语音内容太长，尚未执行。请分成几条短语音发送。'
    return {**data, 'msgtype':'text', 'text':{'content':text.strip() if not error else '语音识别未完成'},
            '_source':'voice', '_voice_error':error}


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
              'sender_id': data['senderStaffId'], 'text': data['text']['content'].strip(),
              **({'source':'voice'} if data.get('_source')=='voice' else {})},
        timeout=(3, 40), allow_redirects=False)
    if response.status_code in (403, 422):
        return '请先在家庭群完成加入；已加入的账号请联系管理员核对成员状态或操作权限。'
    response.raise_for_status()
    reply = response.json()['reply']
    if not isinstance(reply, str) or not reply:
        raise ValueError('INVALID_BACKEND_RESPONSE')
    return reply
