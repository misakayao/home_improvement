import json
import os
from pathlib import Path
from sqlalchemy import select, text
from app.db import Session
from app.models import Family, Member, Child


def seed(session, config):
    # Serialize bootstrap across restarts/processes; never replace existing members.
    session.execute(text('SELECT pg_advisory_xact_lock(87192231)'))
    family = session.scalar(select(Family).where(Family.conversation_id == config['conversation_id']))
    if family:
        return
    family = Family(name='我的家庭', conversation_id=config['conversation_id'])
    session.add(family); session.flush()
    session.add(Member(family_id=family.id, sender_id=config['admin_sender_id'], name='管理员',
                       role='admin', decision_maker=True, active=True))
    session.add_all([Child(family_id=family.id, name='大宝', aliases=['老大']),
                     Child(family_id=family.id, name='二宝', aliases=['老二','小宝'])])


if __name__ == '__main__':
    config = json.loads(Path(os.getenv('BOOTSTRAP_FILE','/app/bootstrap.json')).read_text(encoding='utf-8-sig'))
    with Session.begin() as s:
        seed(s, config)
    print('BOOTSTRAP_OK')
