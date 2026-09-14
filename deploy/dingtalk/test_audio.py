import copy
import unittest
from unittest.mock import patch
from test_core import CallbackTests
from business import normalize_audio, forward


class AudioTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await CallbackTests.asyncSetUp(self)
        self.handler.settings={'mode':'business','allowed_conversation_ids':['group'],'allowed_sender_ids':['001']}
        self.callback.data.update(msgtype='audio',content={'recognition':'打开松下落地灯。'},conversationId='group',senderStaffId='001')

    async def asyncTearDown(self):
        await CallbackTests.asyncTearDown(self)

    async def test_audio_forward_and_dedup(self):
        original=copy.deepcopy(self.callback.data)
        with patch('gateway.forward',return_value='请确认') as f,patch('gateway.send_reply',return_value=True) as send:
            self.assertEqual((await self.handler.process(self.callback))[1],'OK')
            self.assertEqual((await self.handler.process(self.callback))[1],'DUPLICATE')
            self.assertEqual(f.call_args.args[0]['_source'],'voice')
            self.assertEqual(f.call_args.args[0]['text']['content'],'打开松下落地灯。')
            self.assertIn('听到你说',send.call_args.args[1])
            f.assert_called_once()
        self.assertEqual(self.callback.data,original)

    async def test_missing_transcript_no_execution(self):
        for n,content in enumerate([{},None,{'recognition':None},{'recognition':7},{'recognition':' '},{'recognition':'a'*2001}]):
            self.callback.data.update(msgId=str(n),content=content)
            with patch('gateway.forward') as f,patch('gateway.send_reply',return_value=True) as send:
                self.assertEqual((await self.handler.process(self.callback))[1],'OK')
                f.assert_not_called()
                self.assertIn('尚未执行',send.call_args.args[1])

    async def test_voice_private_confirmation(self):
        self.callback.data.update(conversationType='1',conversationId='private',content={'recognition':'确认。'})
        with patch('gateway.forward',return_value='已执行') as f,patch('gateway.send_reply',return_value=True):
            self.assertEqual((await self.handler.process(self.callback))[1],'OK')
            self.assertEqual(f.call_args.args[0]['text']['content'],'确认。')

    async def test_outside_group_ignored(self):
        self.callback.data['conversationId']='unknown'
        with patch('gateway.forward') as f,patch('gateway.send_reply') as send:
            self.assertEqual((await self.handler.process(self.callback))[1],'IGNORED')
            f.assert_not_called();send.assert_not_called()

    async def test_dynamic_member_checked(self):
        self.callback.data['senderStaffId']='new'
        with patch('gateway.member_allowed',return_value=False) as auth,patch('gateway.forward') as f:
            self.assertEqual((await self.handler.process(self.callback))[1],'IGNORED')
            auth.assert_called_once();f.assert_not_called()

    def test_voice_source_sent_to_backend(self):
        data=normalize_audio(self.callback.data)
        with patch('business.Path.read_text',return_value='test-key'),patch('business.requests.post') as post:
            post.return_value.status_code=200;post.return_value.json.return_value={'reply':'提议'}
            forward(data)
            self.assertEqual(post.call_args.kwargs['json']['source'],'voice')

    async def test_failed_reply_can_retry(self):
        with patch('gateway.forward',return_value='提议'),patch('gateway.send_reply',return_value=False):
            self.assertEqual((await self.handler.process(self.callback))[0],500)
            self.assertFalse(self.receipts.seen('mock-message'))
    test_invalid_webhook_not_called = CallbackTests.test_invalid_webhook_not_called
