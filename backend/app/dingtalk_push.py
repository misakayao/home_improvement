"""Official app-robot proactive group API; no session webhook reuse."""
import json
import re
import time
from pathlib import Path
import httpx


class PushError(Exception):
    def __init__(self,code,kind='failed'):
        self.code=code;self.kind=kind
        super().__init__(code)


class DingTalkSender:
    def __init__(self):self.token=None;self.expires=0

    def access_token(self,credential):
        if self.token and time.monotonic()<self.expires:return self.token
        try:
            r=httpx.post('https://api.dingtalk.com/v1.0/oauth2/accessToken',
                json={'appKey':credential['client_id'],'appSecret':credential['client_secret']},
                timeout=httpx.Timeout(10,connect=3),follow_redirects=False)
            if r.status_code!=200:raise PushError('TOKEN_HTTP_'+str(r.status_code),'retry' if r.status_code==429 or r.status_code>=500 else 'failed')
            data=r.json();self.token=data['accessToken'];self.expires=time.monotonic()+max(0,int(data['expireIn'])-120)
            return self.token
        except (httpx.HTTPError,ValueError,KeyError,TypeError):
            raise PushError('TOKEN_UNAVAILABLE','retry') from None

    def send_private(self,sender_id,content):
        return self.send(sender_id,content,private=True)

    def send_private_voice(self,sender_id,content):
        from app.voice_tts import synthesize
        credential,token=self.context(sender_id,True)
        audio,duration=synthesize(content)
        try:
            r=httpx.post('https://oapi.dingtalk.com/media/upload',params={'access_token':token,'type':'voice'},files={'media':('reminder.ogg',audio,'audio/ogg')},timeout=httpx.Timeout(30,connect=3),follow_redirects=False)
            if r.status_code!=200:raise PushError('VOICE_UPLOAD_HTTP_'+str(r.status_code),'retry' if r.status_code==429 or r.status_code>=500 else 'failed')
            data=r.json();media=data.get('media_id')
            if data.get('errcode',0)!=0 or not isinstance(media,str) or not media:raise PushError('VOICE_UPLOAD_REJECTED')
        except (httpx.HTTPError,ValueError,TypeError,AttributeError):raise PushError('VOICE_UPLOAD_FAILED','retry') from None
        return self.send(sender_id,'',private=True,audio=(media,duration))

    def context(self,conversation_id,private):
        try:
            settings=json.loads(Path('/app/dingtalk_settings.json').read_text(encoding='utf-8-sig'))
            destinations=settings.get('allowed_sender_ids' if private else 'allowed_conversation_ids',[])
            if settings.get('mode')!='business' or not settings.get('allowed_sender_ids') or conversation_id not in destinations:
                raise PushError('CONVERSATION_NOT_ALLOWLISTED')
            credential=json.loads(Path('/run/secrets/dingtalk_credentials').read_text(encoding='utf-8-sig'))
            token=self.access_token(credential)
        except (OSError,ValueError,KeyError):raise PushError('PUSH_CONFIG_INVALID') from None
        return credential,token

    def send(self,conversation_id,content,private=False,audio=None):
        credential,token=self.context(conversation_id,private)
        try:
            r=httpx.post('https://api.dingtalk.com/v1.0/robot/'+('oToMessages/batchSend' if private else 'groupMessages/send'),
                headers={'x-acs-dingtalk-access-token':token},
                json={'robotCode':credential['client_id'],**({'userIds':[conversation_id]} if private else {'openConversationId':conversation_id}),
                      'msgKey':'sampleAudio' if audio else 'sampleText','msgParam':json.dumps({'mediaId':audio[0],'duration':str(audio[1])} if audio else {'content':content},ensure_ascii=False)},
                timeout=httpx.Timeout(10,connect=3),follow_redirects=False)
        except (httpx.ConnectError,httpx.ConnectTimeout):raise PushError('CONNECT_FAILED','retry') from None
        except httpx.HTTPError:raise PushError('DELIVERY_UNCERTAIN','unknown') from None
        if r.status_code==429:raise PushError('RATE_LIMIT','retry')
        if r.status_code!=200:
            code='HTTP_'+str(r.status_code)
            try:
                value=r.json().get('code','')
                if isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',value):code=value
            except (ValueError,AttributeError):pass
            raise PushError(code,'unknown' if r.status_code>=500 else 'failed')
        try:
            if private and r.json().get('invalidStaffIdList'):raise PushError('INVALID_RECIPIENT')
            if private and r.json().get('flowControlledStaffIdList'):raise PushError('RECIPIENT_RATE_LIMIT','retry')
            if not r.json().get('processQueryKey'):raise ValueError()
        except (ValueError,AttributeError):raise PushError('DELIVERY_UNCERTAIN','unknown') from None
        return True
