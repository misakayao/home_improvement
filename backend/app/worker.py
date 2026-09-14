import time
from sqlalchemy import update
from app.db import Session
from app.models import Rule, Task, now
from app.notifications import enqueue,deliver_one
from app.dingtalk_push import DingTalkSender
from app.join import deliver_join
from app.reminders import deliver_reminder


def tick(s,clock=None):
    clock=clock or now()
    rules=s.execute(update(Rule).where(Rule.status=='active',Rule.expires_at<=clock).values(status='expired')).rowcount
    tasks=s.execute(update(Task).where(Task.status=='open',Task.due_at<clock).values(status='overdue')).rowcount
    return rules,tasks


if __name__=='__main__':
    print('WORKER_STARTED: rule expiry, overdue tracking and opt-in notifications')
    sender=DingTalkSender()
    while True:
        try:
            with Session.begin() as s:
                rules,tasks=tick(s)
                enqueue(s)
            joined=deliver_join(Session,sender)
            reminder=deliver_reminder(Session,sender)
            if reminder!='idle':print('REMINDER_STATUS '+reminder,flush=True)
            if joined!='idle':print('JOIN_NOTICE_STATUS '+joined,flush=True)
            delivery=deliver_one(Session,sender)
            if delivery!='idle':print('PUSH_STATUS '+delivery,flush=True)
            if rules or tasks:print(f'WORKER_UPDATED rules={rules} tasks={tasks}',flush=True)
        except Exception:
            print('WORKER_RETRY: database operation failed',flush=True)
        time.sleep(2)
