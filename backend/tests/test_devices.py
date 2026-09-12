import json
import httpx
import pytest
from app import devices
from test_workflows import clean, command, count
from app.models import Audit, Member
from app.db import Session
from sqlalchemy import select


@pytest.fixture
def ha(tmp_path, monkeypatch):
    token = tmp_path / 'token'
    token.write_text('test-token')
    cfg = tmp_path / 'devices.json'
    cfg.write_text(json.dumps({'families': {'1': {'url': 'http://ha.test', 'token_file': str(token),
                                                 'devices': {'客厅灯': 'light.living'}}}}))
    monkeypatch.setenv('DEVICE_CONFIG_FILE', str(cfg))
    calls = []
    state = {'value': 'off', 'failure': None, 'lag': False}
    def transport(req):
        assert req.headers['Authorization'] == 'Bearer test-token'
        calls.append(req)
        if req.method == 'POST':
            if state['failure']:
                raise httpx.ReadTimeout('test', request=req)
            assert req.url.path in ('/api/services/light/turn_on', '/api/services/light/turn_off')
            assert json.loads(req.content) == {'entity_id': 'light.living'}
            if not state['lag']:
                state['value'] = req.url.path.rsplit('_', 1)[1]
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={'entity_id': 'light.living', 'state': state['value']})
    real = httpx.Client
    monkeypatch.setattr(devices.httpx, 'Client', lambda **kw: real(**kw, transport=httpx.MockTransport(transport)))
    return calls, state, cfg


def test_admin_voice_dictation_and_receipt(ha, monkeypatch):
    monkeypatch.setenv('ASSISTANT_ENABLED', '1')
    assert command('设备列表')['kind'] == 'device_list'
    first = command('打开客厅灯。', message='voice-1')
    assert first['kind'] == 'device_completed'
    assert command('打开客厅灯。', message='voice-1') == first
    assert len([r for r in ha[0] if r.method == 'POST']) == 1
    assert command('设备状态客厅灯')['reply'] == '客厅灯：on'
    assert command('关闭客厅灯')['kind'] == 'device_completed'
    assert count(Audit) == 2


@pytest.mark.parametrize('sender', ['002', '003'])
def test_non_admin_no_network(ha, sender):
    assert command('打开客厅灯', sender=sender)['kind'] == 'rejected'
    assert not ha[0]


def test_inactive_admin(ha):
    from app.service import AccessDenied
    with Session.begin() as s:
        s.scalar(select(Member).where(Member.sender_id == '001')).active = False
    with pytest.raises(AccessDenied):
        command('打开客厅灯')
    assert not ha[0]


@pytest.mark.parametrize('text', ['打开全部灯', '打开客厅灯并关闭风扇', '打开门锁', '打开light.living'])
def test_exact_target_only(ha, text):
    assert command(text)['kind'] == 'rejected'
    assert not ha[0]


def test_offline_and_already_set(ha):
    ha[1]['value'] = 'unavailable'
    assert command('打开客厅灯')['kind'] == 'rejected'
    ha[1]['value'] = 'on'
    assert command('打开客厅灯')['kind'] == 'device_unchanged'
    assert not [r for r in ha[0] if r.method == 'POST']


def test_timeout_is_receipted_not_retried(ha):
    ha[1]['failure'] = True
    assert command('打开客厅灯', message='timeout')['kind'] == 'device_uncertain'
    assert command('打开客厅灯', message='timeout')['kind'] == 'device_uncertain'
    assert len([r for r in ha[0] if r.method == 'POST']) == 1


def test_no_false_completion(ha):
    ha[1]['lag'] = True
    assert command('打开客厅灯')['kind'] == 'device_pending'


def test_cross_family_and_missing_config(ha):
    cfg = json.loads(ha[2].read_text())
    cfg['families']['2'] = cfg['families'].pop('1')
    ha[2].write_text(json.dumps(cfg))
    assert command('打开客厅灯')['kind'] == 'rejected'
    assert not ha[0]


def test_forbidden_domain(ha):
    cfg = json.loads(ha[2].read_text())
    cfg['families']['1']['devices']['门锁'] = 'lock.front'
    ha[2].write_text(json.dumps(cfg))
    assert command('打开门锁')['kind'] == 'rejected'
    assert not ha[0]
