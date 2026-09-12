import unittest
from fastapi.testclient import TestClient
from app import app,extract_new,official_url,parse,validate_png,state
from unittest.mock import patch
import time

class ProbeTests(unittest.TestCase):
    def test_old_records_ignored(self):
        self.assertEqual(extract_new([{'time':5,'query':'家庭助手测试旧话'}],10,10),([],10))
    def test_prefix_only(self):
        rows=[{'time':11,'query':'普通聊天'},{'time':12,'query':'家庭助手测试准备书包'}]
        hits,cursor=extract_new(rows,10,10)
        self.assertEqual(len(hits),1);self.assertEqual(cursor,12)
        self.assertEqual(extract_new(rows,10,cursor)[0],[])
    def test_https_hosts(self):
        self.assertTrue(official_url('https://account.xiaomi.com/longPolling/loginUrl'))
        for v in ('http://account.xiaomi.com','https://account.xiaomi.com.evil.test','https://user@account.xiaomi.com','https://localhost/'):
            self.assertFalse(official_url(v))
    def test_json_prefix(self):self.assertEqual(parse('&&&START&&&{"code":0}'),{'code':0})
    def test_official_png_passthrough(self):
        png=b'\x89PNG\r\n\x1a\n' + b'test-image'
        self.assertEqual(validate_png(png),png)
        with patch.dict(state,{'qr_png':png,'login_expires':time.time()+60}):
            r=TestClient(app).get('/qr.png')
            self.assertEqual(r.content,png)
            self.assertEqual(r.headers['content-type'],'image/png')
            self.assertEqual(r.headers['cache-control'],'no-store')
        with self.assertRaises(ValueError):validate_png(b'https://account.xiaomi.com/pass/qr/login')
    def test_expired_qr_hidden(self):
        with patch.dict(state,{'qr_png':b'old','login_expires':0}):
            self.assertEqual(TestClient(app).get('/qr.png').status_code,404)
    def test_csrf_and_host(self):
        c=TestClient(app)
        self.assertEqual(c.post('/stop').status_code,403)
        self.assertEqual(c.post('/stop',headers={'x-local-action':'1','origin':'https://evil.test'}).status_code,403)
        self.assertEqual(c.get('/status',headers={'host':'evil.test'}).status_code,403)
        self.assertEqual(c.post('/stop',headers={'x-local-action':'1'}).status_code,200)
    def test_no_control_routes_or_tokens(self):
        paths={r.path for r in app.routes}
        self.assertFalse(any('task' in p or 'speak' in p or 'service' in p for p in paths))
        self.assertNotIn('serviceToken',TestClient(app).get('/status').text)

if __name__=='__main__':unittest.main()
