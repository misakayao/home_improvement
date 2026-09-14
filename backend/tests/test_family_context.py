from unittest.mock import patch
from app.family_context import family_background
from app.recording import extract, Transcript


def test_facts_and_scope():
    context = family_background(1)
    for fact in ('宸宸', '大宝', '优优', '二宝', '婉君', '姚鑫磊', '07:00', '7点多', '07:50', '08:10', '西安'):
        assert fact in context
    assert family_background(2) == ''
    assert family_background(None) == ''


def test_recording_context_is_not_a_task():
    with patch('app.recording.model_turn', return_value={'answer': '{"tasks":[]}'}) as model:
        assert extract(Transcript(text='宸宸一般七点多起床'), family_id=1)['tasks'] == []
        prompt = model.call_args.args[0][0]['content']
        assert '07:50' in prompt and '不从作息补造截止时间' in prompt
        assert model.call_args.kwargs['use_tools'] is False


def test_unscoped_recording_has_no_private_profile():
    with patch('app.recording.model_turn', return_value={'answer': '{"tasks":[]}'}) as model:
        extract(Transcript(text='今天早上好'))
        assert '姚鑫磊' not in model.call_args.args[0][0]['content']
