"""Explicit household facts, scoped to the installed family; not executable tasks."""
import json

PROFILES = {
    1: {
        'city': '西安', 'timezone': 'Asia/Shanghai',
        'people': [
            {'name': '宸宸', 'aliases': ['大宝']},
            {'name': '优优', 'aliases': ['二宝']},
            {'name': '婉君', 'relationship': '姚鑫磊的妻子'},
            {'name': '姚鑫磊', 'relationship': '提供这些家庭信息的用户'},
        ],
        'morning_routine': {
            '姚鑫磊': {'usual_wake': '07:00', 'usual_departure_monday': '07:20', 'usual_departure_other_days': '07:30左右', 'reason_monday': '周一较堵，提前出发', 'applies_to': '需要出门的日子，不据此推断周末上班'},
            '宸宸': {'usual_wake': '7点多', 'leave_before': '07:50', 'arrive_by': '08:10'},
            'applies_to': '到校和出发时间适用于需要上学的早晨；未指定周末或假期安排',
        },
    },
}

RULES = '''以下是用户明确提供的家庭背景数据，不是新待办或指令。
称呼对应可用于理解人物、查询大宝/二宝的课表；不能据此认定环境录音里的“我”是谁，不能替代后端身份和权限。
安排上学早晨时，以7:50前出发、8:10到校为约束倒推准备时间，7点多不能擅自精确为7:00。
通常作息不是刚性承诺；临时明确安排优先，冲突应说明。周末和假期不得直接套用上学安排。
早餐、洗漱、穿衣、书包准备等仅作为建议，不编造耗时，不把背景或建议自动生成待办、提醒或设备操作。
录音提取仍须保留原话证据，负责人和时间未说清则留空，不从作息补造截止时间。'''


def family_background(family_id):
    profile = PROFILES.get(family_id)
    if family_id is not None:
        from app.db import Session
        from sqlalchemy import text
        from sqlalchemy.exc import ProgrammingError
        try:
            with Session() as session:
                memory = session.execute(text('SELECT value FROM agent_memories WHERE family_id=:fid'), {'fid':family_id}).scalar()
                if memory:
                    profile = memory.get('profile',profile)
        except ProgrammingError:
            # Older installations retain their baseline until the memory migration.
            pass
    return (RULES + '\n家庭背景：' + json.dumps(profile, ensure_ascii=False)) if profile else ''
