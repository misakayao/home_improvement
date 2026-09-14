import asyncio
import json
import logging
import sys
from pathlib import Path

import dingtalk_stream
import requests

from core import Receipts, credentials, response_for, valid_webhook
from business import allowed, forward, candidate, application, member_allowed, private_admin, normalize_audio


class StreamClient(dingtalk_stream.DingTalkStreamClient):
    def open_connection(self):
        try:
            response = requests.post(self.OPEN_CONNECTION_API,
                json={"clientId": self.credential.client_id,
                      "clientSecret": self.credential.client_secret,
                      "subscriptions": [{"type": "CALLBACK", "topic": dingtalk_stream.ChatbotMessage.TOPIC}]},
                timeout=(5, 15), allow_redirects=False)
            if response.status_code != 200:
                print(f"STREAM_AUTH_HTTP_{response.status_code}", flush=True)
                return None
            connection = response.json()
            if not isinstance(connection, dict) or not str(connection.get("endpoint", "")).startswith("wss://") or not connection.get("ticket"):
                print("STREAM_AUTH_INVALID_RESPONSE", flush=True)
                return None
            print("STREAM_AUTH_ACCEPTED", flush=True)
            return connection
        except (requests.RequestException, ValueError):
            print("STREAM_AUTH_NETWORK_ERROR", flush=True)
            return None

    async def keepalive(self, websocket):
        print("STREAM_CONNECTED", flush=True)
        return await super().keepalive(websocket)


def send_reply(url, text):
    # Never print webhook URLs, payloads, credentials or HTTP error bodies.
    try:
        r = requests.post(url, json={"msgtype": "text", "text": {"content": text}},
                          timeout=(5, 10), allow_redirects=False)
        return r.status_code == 200 and r.json().get("errcode") == 0
    except (requests.RequestException, ValueError):
        return False


class Handler(dingtalk_stream.ChatbotHandler):
    def __init__(self, settings, receipts):
        super().__init__()
        self.settings = settings
        self.receipts = receipts
        self.lock = asyncio.Lock()

    async def process(self, callback):
        data = callback.data
        if not isinstance(data, dict):
            return dingtalk_stream.AckMessage.STATUS_OK, "IGNORED"
        if self.settings.get('mode') == 'business':
            data = normalize_audio(data)
        try:
            reply = response_for(data, self.settings)
        except (AttributeError, TypeError):
            return dingtalk_stream.AckMessage.STATUS_OK, "IGNORED"
        business = allowed(data, self.settings) or private_admin(data,self.settings)
        potential=candidate(data,self.settings)
        if reply is None and not business and not potential:
            return dingtalk_stream.AckMessage.STATUS_OK, "IGNORED"
        message_id = data.get("msgId")
        webhook = data.get("sessionWebhook")
        if not isinstance(message_id, str) or not message_id or not valid_webhook(webhook):
            return dingtalk_stream.AckMessage.STATUS_OK, "INVALID_CALLBACK"
        async with self.lock:
            if self.receipts.seen(message_id):
                return dingtalk_stream.AckMessage.STATUS_OK, "DUPLICATE"
            if not business and potential:
                try:
                    business=application(data) or await asyncio.to_thread(member_allowed,data)
                except (requests.RequestException,OSError,ValueError,TypeError,KeyError):
                    return 500,'RETRY'
                if not business:return dingtalk_stream.AckMessage.STATUS_OK,'IGNORED'
            if business and data.get('_voice_error'):
                reply = data['_voice_error']
            elif business:
                try:
                    reply = await asyncio.to_thread(forward, data)
                    if data.get('_source') == 'voice':
                        reply = '听到你说：'+data['text']['content']+'\n\n'+reply
                except (requests.RequestException, OSError, ValueError, KeyError, TypeError):
                    print('BACKEND_FAILED', flush=True)
                    return 500, 'RETRY'
            if not await asyncio.to_thread(send_reply, webhook, reply):
                print("REPLY_FAILED", flush=True)
                return 500, "RETRY"
            self.receipts.mark(message_id)
            print("REPLY_SENT", flush=True)
        return dingtalk_stream.AckMessage.STATUS_OK, "OK"


def main():
    # The SDK may log complete callbacks/tickets; suppress SDK logging in this bootstrap service.
    logging.disable(logging.CRITICAL)
    try:
        client_id, secret = credentials("/run/secrets/dingtalk_credentials")
        settings = json.loads(Path("settings.json").read_text(encoding="utf-8-sig"))
        if settings.get("mode") not in ("connection_test", "business"):
            raise ValueError("ONLY_CONNECTION_TEST_MODE_SUPPORTED")
        for field in ("allowed_conversation_ids", "allowed_sender_ids"):
            if not isinstance(settings.get(field), list) or not all(isinstance(x, str) for x in settings[field]):
                raise ValueError("SETTINGS_INVALID")
            if settings['mode'] == 'business' and not settings[field]:
                raise ValueError('SETTINGS_INVALID')
        if settings['mode'] == 'business' and len(Path('/run/secrets/backend_service_key').read_text().strip()) < 32:
            raise ValueError('SETTINGS_INVALID')
    except (OSError, ValueError) as exc:
        code = str(exc) if str(exc) in {"CREDENTIALS_REQUIRED", "CREDENTIALS_FILE_INVALID", "ONLY_CONNECTION_TEST_MODE_SUPPORTED", "SETTINGS_INVALID"} else "SETTINGS_INVALID"
        print(code, flush=True)
        return 2
    Path("/data").mkdir(exist_ok=True)
    client = StreamClient(dingtalk_stream.Credential(client_id, secret))
    client.register_callback_handler(dingtalk_stream.ChatbotMessage.TOPIC, Handler(settings, Receipts("/data/receipts.sqlite3")))
    print('STREAM_CONNECTING: ' + settings['mode'], flush=True)
    client.start_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
