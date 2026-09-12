import json
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
from core import credentials, response_for, valid_webhook, Receipts


class Tests(unittest.TestCase):
    def setUp(self):
        self.settings = {"mode": "connection_test", "allowed_conversation_ids": [], "allowed_sender_ids": []}
        self.data = {"msgtype": "text", "text": {"content": "测试连接"}, "conversationId": "test-group", "senderStaffId": "test-user"}

    def test_ping(self):
        self.assertIn("连接成功", response_for(self.data, self.settings))

    def test_unknown_command(self):
        self.data['text']['content'] = '打开门锁'
        self.assertIsNone(response_for(self.data, self.settings))

    def test_no_voice(self):
        self.data['msgtype'] = 'audio'
        self.assertIsNone(response_for(self.data, self.settings))

    def test_allowlist(self):
        self.settings['allowed_conversation_ids'] = ['other']
        self.assertIsNone(response_for(self.data, self.settings))
        self.settings['allowed_conversation_ids'] = ['test-group']
        self.settings['allowed_sender_ids'] = ['other']
        self.assertIsNone(response_for(self.data, self.settings))
        self.settings['allowed_sender_ids'] = ['test-user']
        self.assertIsNotNone(response_for(self.data, self.settings))

    def test_mode(self):
        self.settings['mode'] = 'production'
        self.assertIsNone(response_for(self.data, self.settings))

    def test_webhook(self):
        self.assertTrue(valid_webhook('https://oapi.dingtalk.com/robot/send?session=fake'))
        self.assertTrue(valid_webhook('https://oapi.dingtalk.com/robot/sendBySession?session=fake'))
        for url in ['http://oapi.dingtalk.com/robot/send','https://evil.example/robot/send','https://oapi.dingtalk.com.evil.example/robot/send','https://user@oapi.dingtalk.com/robot/send',None]:
            self.assertFalse(valid_webhook(url))

    def test_credentials(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'credentials.json'
            p.write_text('{"client_id":"","client_secret":""}')
            with self.assertRaisesRegex(ValueError,'CREDENTIALS_REQUIRED'): credentials(p)
            p.write_text(json.dumps({'client_id':'test-id','client_secret':'test-only-secret'}))
            self.assertEqual(credentials(p), ('test-id','test-only-secret'))

    def test_dedup_persistence(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'receipts.sqlite3'
            r=Receipts(p)
            self.assertFalse(r.seen('fake-message'))
            r.mark('fake-message');r.mark('fake-message');r.db.close()
            r=Receipts(p)
            self.assertTrue(r.seen('fake-message'))
            self.assertFalse(r.seen('another-message'))
            r.db.close()


class CallbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from gateway import Handler
        self.tmp = tempfile.TemporaryDirectory()
        self.receipts = Receipts(Path(self.tmp.name)/'test.sqlite3')
        self.handler = Handler({'mode':'connection_test'}, self.receipts)
        self.callback = SimpleNamespace(data={'msgtype':'text','text':{'content':'ping'},
            'msgId':'mock-message', 'sessionWebhook':'https://oapi.dingtalk.com/robot/send?test=1'})

    async def asyncTearDown(self):
        self.receipts.db.close()
        self.tmp.cleanup()

    async def test_duplicate_callback(self):
        with patch('gateway.send_reply', return_value=True) as send:
            self.assertEqual((await self.handler.process(self.callback))[0],200)
            self.assertEqual((await self.handler.process(self.callback))[1],'DUPLICATE')
            self.assertEqual(send.call_count,1)

    async def test_failed_reply_can_retry(self):
        with patch('gateway.send_reply',return_value=False):
            self.assertEqual((await self.handler.process(self.callback))[0],500)
        self.assertFalse(self.receipts.seen('mock-message'))

    async def test_invalid_webhook_not_called(self):
        self.callback.data['sessionWebhook']='https://example.com/'
        with patch('gateway.send_reply') as send:
            self.assertEqual((await self.handler.process(self.callback))[1],'INVALID_CALLBACK')
            send.assert_not_called()

    async def test_malformed_message_ignored(self):
        self.callback.data['text']=None
        self.assertEqual((await self.handler.process(self.callback))[1],'IGNORED')


if __name__ == '__main__':
    unittest.main()
