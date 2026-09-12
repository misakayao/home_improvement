from datetime import timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select,func,update
from sqlalchemy.dialects.postgresql import insert
from app.models import PushPolicy,Notification,Task,Family,Member,now
from app.dingtalk_push import PushError


def policy_action(s,family,actor,enabled=None):
    from app.service import DomainError,result,audit
    p=s.scalar(select(PushPolicy).where(PushPolicy.family_id==family.id))
    if enabled is not None:
        if actor.role!='admin':raise DomainError('提醒开关请由家庭管理员调整。')
        if p is None:
            p=PushPolicy(family_id=family.id,enabled=False,enabled_at=now());s.add(p);s.flush()
        if enabled and not p.enabled:p.enabled_at=now()
        p.enabled=enabled
        if not enabled:
            s.execute(update(Notification).where(Notification.family_id==family.id,Notification.status.in_(['pending','retry'])).values(status='cancelled'))
        audit(s,family,actor,'push_enabled' if enabled else 'push_disabled','family')
    problems=s.scalar(select(func.count()).select_from(Notification).where(Notification.family_id==family.id,Notification.status.in_(['failed','unknown'])))
    return result(('到期提醒已开启。' if p and p.enabled else '到期提醒已关闭。')+
        '每项待办到期后向当前绑定群提醒一次；完成的不再提醒，不补发开启前已逾期任务。'+
        f'\n发送失败或结果待核查：{problems} 条。','push_policy')


def enqueue(s,clock=None):
    clock=clock or now()
    rows=s.execute(select(Task.id,Task.family_id).join(PushPolicy,PushPolicy.family_id==Task.family_id).where(
        PushPolicy.enabled.is_(True),Task.status.in_(['open','overdue']),Task.due_at<=clock,Task.due_at>=PushPolicy.enabled_at)).all()
    for task,family in rows:
        s.execute(insert(Notification).values(task_id=task,family_id=family,status='pending',attempts=0,available_at=clock).on_conflict_do_nothing(index_elements=['task_id']))


def deliver_one(session_factory,sender,clock=None):
    clock=clock or now()
    with session_factory.begin() as s:
        # A process crash after transmission is ambiguous: never blindly resend.
        s.execute(update(Notification).where(Notification.status=='sending',Notification.available_at<clock).values(status='unknown',error_code='WORKER_INTERRUPTED'))
        item=s.scalar(select(Notification).where(Notification.status.in_(['pending','retry']),Notification.available_at<=clock).order_by(Notification.id).with_for_update(skip_locked=True).limit(1))
        if not item:return 'idle'
        task=s.get(Task,item.task_id)
        policy=s.scalar(select(PushPolicy).where(PushPolicy.family_id==item.family_id))
        if task.status=='done' or not policy or not policy.enabled:
            item.status='cancelled';return 'cancelled'
        family=s.get(Family,item.family_id);assignee=s.get(Member,task.assignee_id)
        payload=f'待办到期提醒 T{task.id}\n{task.title}\n负责人：{assignee.name}\n截止：{task.due_at.astimezone(ZoneInfo("Asia/Shanghai")):%m-%d %H:%M}\n完成后告诉我“完成任务 T{task.id}”。'
        destination=family.conversation_id;identifier=item.id
        item.status='sending';item.attempts+=1;item.available_at=clock+timedelta(minutes=2)
    # Transaction is committed before external delivery; unique task_id prevents double enqueue.
    try:
        sender.send(destination,payload)
        status,code='sent',None
    except PushError as e:status,code=e.kind,e.code
    with session_factory.begin() as s:
        item=s.get(Notification,identifier)
        if status=='retry' and item.attempts>=3:status='failed'
        item.status=status;item.error_code=code
        if status=='sent':item.sent_at=clock
        if status=='retry':item.available_at=clock+timedelta(seconds=60*2**(item.attempts-1))
    return status
