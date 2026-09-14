from unittest.mock import patch
import uuid
import pytest
from app.db import Session
from app.service import handle_command
from app.main import Command
from test_workflows import clean,NOW
from test_devices import ha

def voice(text,message=None,sender='001'):
    with Session.begin() as s:
        return handle_command(s,{'message_id':message or str(uuid.uuid4()),'conversation_id':'group-test','sender_id':sender,'text':text,'source':'voice'},NOW)

def test_voice_direct_device_requires_confirmation(ha):
    with patch('app.assistant.model_turn',return_value={'skill':'device_control','args':{'name':'客厅灯','action':'on'}}):
        r=voice('打开客厅灯。')
    assert r['kind']=='skill_pending'
    assert not ha[0]
    result=voice('确认。','confirm-voice-once')
    assert result['kind']=='device_completed'
    assert voice('确认。','confirm-voice-once')==result
    assert len([r for r in ha[0] if r.method=='POST'])==1

def test_voice_cancel_and_permission(ha):
    with patch('app.assistant.model_turn',return_value={'skill':'device_control','args':{'name':'客厅灯','action':'on'}}):
        assert voice('打开客厅灯')['kind']=='skill_pending'
    assert voice('取消。')['kind']=='proposal_cancelled'
    assert not ha[0]
    with patch('app.assistant.model_turn',return_value={'skill':'device_control','args':{'name':'客厅灯','action':'on'}}):
        assert voice('打开客厅灯',sender='003')['kind']=='skill_pending'
    assert voice('确认',sender='003')['kind']=='rejected'
    assert not ha[0]

def test_source_schema_and_default_compatibility():
    d=dict(message_id='m',conversation_id='c',sender_id='s',text='hi')
    assert Command(**d).model_dump(exclude_defaults=True)==d
    with pytest.raises(ValueError):Command(**d,source='unsafe')
