from unittest.mock import patch
import pytest
from test_devices import ha
from test_workflows import clean, command
from app.skills import validated, capability_context

@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv('ASSISTANT_ENABLED','1')

def test_discovery_and_query(ha):
    names={x['name'] for x in capability_context()['available_operations']}
    assert {'devices_list','device_state','device_control'} <= names
    with patch('app.assistant.model_turn',side_effect=[{'skill':'devices_list','args':{}},{'answer':'已找到设备'}]):
        assert command('家里有哪些设备可以控制')['kind']=='device_list'
    with patch('app.assistant.model_turn',side_effect=[{'skill':'device_state','args':{'name':'客厅灯'}},{'answer':'灯现在关着'}]):
        assert command('帮我看看客厅灯的状态')['kind']=='device_state'
    assert not [r for r in ha[0] if r.method=='POST']

def test_confirmed_control_and_deduplication(ha):
    with patch('app.assistant.model_turn',return_value={'skill':'device_control','args':{'name':'客厅灯','action':'on'}}):
        assert command('帮我把客厅灯打开')['kind']=='skill_pending'
    assert not ha[0]
    response=command('确认',message='device-confirm-once')
    assert response['kind']=='device_completed'
    assert command('确认',message='device-confirm-once')==response
    assert len([r for r in ha[0] if r.method=='POST'])==1

def test_cancel_and_non_admin(ha):
    with patch('app.assistant.model_turn',return_value={'skill':'device_control','args':{'name':'客厅灯','action':'on'}}):
        assert command('帮我把客厅灯打开')['kind']=='skill_pending'
    assert command('取消')['kind']=='proposal_cancelled'
    assert not ha[0]
    with patch('app.assistant.model_turn',side_effect=[{'skill':'devices_list','args':{}}]):
        assert command('家里有哪些设备',sender='003')['kind']=='rejected'
    assert not ha[0]

def test_device_arguments_reject_injection():
    for args in [{'name':'客厅灯\n关闭风扇','action':'on'},{'name':'客厅灯','action':'toggle'}]:
        with pytest.raises(ValueError):validated('device_control',args)
