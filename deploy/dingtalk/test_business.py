from unittest.mock import patch
import requests
from test_core import CallbackTests
from business import allowed, forward


class BusinessTests(CallbackTests):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.handler.settings = {'mode':'business', 'allowed_conversation_ids':['group'], 'allowed_sender_ids':['001']}
        self.callback.data.update(conversationId='group', senderStaffId='001')
        self.callback.data['text']['content'] = '帮助'

    async def test_forward_and_dedup(self):
        with patch('gateway.forward', return_value='业务帮助') as forward, patch('gateway.send_reply', return_value=True) as send:
            self.assertEqual((await self.handler.process(self.callback))[0], 200)
            self.assertEqual((await self.handler.process(self.callback))[1], 'DUPLICATE')
            forward.assert_called_once()
            self.assertEqual(send.call_args.args[1], '业务帮助')

    async def test_backend_failure_retry(self):
        with patch('gateway.forward', side_effect=requests.ConnectionError), patch('gateway.send_reply') as send:
            self.assertEqual((await self.handler.process(self.callback))[0], 500)
            send.assert_not_called()
            self.assertFalse(self.receipts.seen('mock-message'))

    async def test_unauthorized_no_backend(self):
        self.callback.data['senderStaffId'] = 'other'
        with patch('gateway.forward') as forward, patch('gateway.member_allowed',return_value=False):
            self.assertEqual((await self.handler.process(self.callback))[1], 'IGNORED')
            forward.assert_not_called()

    async def test_applicant_and_dynamic_member(self):
        self.callback.data['senderStaffId']='new-person'
        self.callback.data['text']['content']='申请加入 妈妈'
        with patch('gateway.member_allowed') as auth, patch('gateway.forward',return_value='已提交'), patch('gateway.send_reply',return_value=True):
            self.assertEqual((await self.handler.process(self.callback))[1],'OK')
            auth.assert_not_called()
        self.callback.data['msgId']='second-message'
        self.callback.data['text']['content']='家庭信息'
        with patch('gateway.member_allowed',return_value=True),patch('gateway.forward',return_value='家庭'),patch('gateway.send_reply',return_value=True):
            self.assertEqual((await self.handler.process(self.callback))[1],'OK')

    async def test_private_admin(self):
        self.callback.data.update(conversationId='private-unbound',conversationType='1')
        self.callback.data['text']['content']='批准加入 J1 | 家长'
        with patch('gateway.forward',return_value='批准'),patch('gateway.send_reply',return_value=True):
            self.assertEqual((await self.handler.process(self.callback))[1],'OK')

    async def test_private_chat_and_dynamic_member(self):
        self.callback.data.update(conversationId='private-unbound',conversationType='1',senderStaffId='new-member')
        self.callback.data['text']['content']='今天有哪些待办'
        with patch('gateway.forward',return_value='待办列表') as forward,patch('gateway.send_reply',return_value=True),patch('gateway.member_allowed') as auth:
            self.assertEqual((await self.handler.process(self.callback))[1],'OK')
            forward.assert_called_once()
            auth.assert_not_called()

    async def test_private_denied_gets_feedback(self):
        self.callback.data.update(conversationId='private-unbound',conversationType='1',senderStaffId='unknown')
        with patch('gateway.forward',return_value='请先在家庭群完成加入'),patch('gateway.send_reply',return_value=True) as send:
            self.assertEqual((await self.handler.process(self.callback))[1],'OK')
            self.assertIn('加入',send.call_args.args[1])

    async def test_private_invalid_text_ignored(self):
        self.callback.data.update(conversationId='private-unbound',conversationType='1')
        self.callback.data['text']['content']='  '
        with patch('gateway.forward') as forward:
            self.assertEqual((await self.handler.process(self.callback))[1],'IGNORED')
            forward.assert_not_called()

    def test_private_forward_endpoint_and_identity(self):
        self.callback.data.update(conversationId='private-unbound',conversationType='1',senderStaffId='member')
        with patch('business.Path.read_text',return_value='test-service-key'),patch('business.requests.post') as post:
            post.return_value.status_code=200
            post.return_value.json.return_value={'reply':'你好'}
            self.assertEqual(forward(self.callback.data),'你好')
            self.assertTrue(post.call_args.args[0].endswith('/v1/private-commands'))
            self.assertEqual(post.call_args.kwargs['json']['sender_id'],'member')
            self.assertEqual(post.call_args.kwargs['json']['conversation_id'],'private-unbound')
            self.assertFalse(post.call_args.kwargs['allow_redirects'])

    async def test_dynamic_failure_closed(self):
        self.callback.data['senderStaffId']='new-person'
        with patch('gateway.member_allowed',side_effect=requests.ConnectionError),patch('gateway.forward') as f:
            self.assertEqual((await self.handler.process(self.callback))[0],500)
            f.assert_not_called()

    async def test_empty_allowlist_closed(self):
        self.handler.settings['allowed_sender_ids'] = []
        self.assertFalse(allowed(self.callback.data, self.handler.settings))

    async def test_duplicate_callback(self):
        with patch('gateway.forward', return_value='ok'):
            await super().test_duplicate_callback()

    async def test_failed_reply_can_retry(self):
        with patch('gateway.forward', return_value='ok'):
            await super().test_failed_reply_can_retry()
