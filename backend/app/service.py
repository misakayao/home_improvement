"""Family workflows with explicit administrator device commands."""
import hashlib
import json
import re
import os
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select, func, or_
from app.models import Family, Member, Child, Rule, Approval, Event, Task, Receipt, Audit, now
from app.natural import extract
from app.llm import extract_model
from app.devices import is_command as device_command, all_off_command

TZ = ZoneInfo('Asia/Shanghai')
HELP = '''家庭协作指令（分隔符使用 |）：
管理员设备指令：设备列表 / 打开设备名称 / 关闭设备名称 / 设备状态设备名称。支持手机语音输入转文字。
也可以直接描述：二宝今天中午没睡着（整理后需确认）。
支持正常对话、自然语言查询与操作；回复“确认”处理当前待执行事项，“清空对话”重置短期上下文。
家庭信息 / 今日记录 / 今日待办 / 待办 / 规则 / 规则草案
记录事件 二宝 | 午睡 | 今天中午没睡着
确认事件 E编号 / 取消事件 E编号
生成待办 E编号 | 晚上确认作息 | 24
新建待办 二宝 | 准备明天用品 | 24
完成任务 T编号
规则草案 P1 | 二宝 | 午睡 | 家庭商定的具体要求
批准规则 R编号
修订规则 R编号 | 新的具体要求
临时规则 P1 | 二宝 | 午睡 | 2026-12-31 20:00 | 临时要求
期限单位：小时；日期按北京时间。长期规则及 P0 需两位不同决策成员批准。
记录先待确认；仅匹配到已生效 P0/P1 规则时自动生成待办。当前未启用主动推送。'''


class DomainError(Exception):
    pass


class AccessDenied(Exception):
    pass


class IdempotencyConflict(Exception):
    pass


def result(reply, kind='info', resource_id=None):
    return {'reply': reply, 'kind': kind, 'resource_id': resource_id}


def fields(body, count):
    items = [p.strip() for p in body.replace('｜','|').split('|')]
    if len(items) != count or not all(items):
        raise DomainError('字段不完整。发送“帮助”查看格式；各字段用 | 分隔。')
    return items


def bounded(value, limit, label):
    if not value or len(value) > limit:
        raise DomainError(f'{label}需要 1～{limit} 个字符。')
    return value


def resource_id(value, prefix):
    if not re.fullmatch(prefix + r'[1-9]\d{0,8}', value.upper()):
        raise DomainError(f'请提供 {prefix} 开头的有效编号。')
    return int(value[1:])


def audit(s, family, actor, action, target):
    s.add(Audit(family_id=family.id, actor_id=actor.id, action=action, target=target))


def child_for(s, family, name):
    children = s.scalars(select(Child).where(Child.family_id == family.id)).all()
    found = [c for c in children if name == c.name or name in c.aliases]
    if len(found) != 1:
        raise DomainError('孩子名称未匹配。发送“家庭信息”查看可用名称。')
    return found[0]


def owned(s, model, family, rid, prefix):
    obj = s.scalar(select(model).where(model.id == resource_id(rid, prefix), model.family_id == family.id))
    if not obj:
        raise DomainError('未找到该编号。')
    return obj


def decision(actor):
    if not actor.decision_maker:
        raise DomainError('此操作需要家庭决策成员确认。')


def active_rule(s, family, child_id, topic, clock):
    return s.scalar(select(Rule).where(Rule.family_id == family.id, Rule.child_id == child_id,
        Rule.topic == topic, Rule.status == 'active', or_(Rule.expires_at.is_(None), Rule.expires_at > clock))
        .order_by(Rule.temporary.desc(), Rule.created_at.desc(), Rule.id.desc()).limit(1))


def create_task(s, family, actor, child_id, title, hours, clock, event=None, priority='P1'):
    bounded(title, 500, '任务内容')
    assignee = s.scalar(select(Member).where(Member.family_id == family.id, Member.role == 'admin', Member.active.is_(True)).order_by(Member.id)) or actor
    task = Task(family_id=family.id, child_id=child_id, assignee_id=assignee.id,
                title=title, due_at=clock+timedelta(hours=hours), priority=priority,
                event_id=event.id if event else None, created_at=clock)
    s.add(task); s.flush()
    audit(s, family, actor, 'task_created', f'T{task.id}')
    return task


def parse_hours(value):
    if not re.fullmatch(r'[1-9]\d{0,2}', value) or int(value) > 168:
        raise DomainError('处理期限请填写 1～168 的整数小时。')
    return int(value)


def dispatch(s, family, actor, text, clock):
    text = text.strip()
    if device_command(text):
        from app.devices import handle as handle_device
        return handle_device(s,family,actor,text)
    from app.join import admin_command,review
    if admin_command(text):return review(s,family,actor,text,clock)
    command, _, body = text.partition(' ')
    body = body.strip()
    if text in ('提醒状态','开启提醒','关闭提醒'):
        from app.notifications import policy_action
        return policy_action(s,family,actor,None if text=='提醒状态' else text=='开启提醒')
    if text in ('帮助','help','菜单'):
        return result(HELP)
    if text == '家庭信息':
        children = s.scalars(select(Child).where(Child.family_id == family.id).order_by(Child.id)).all()
        count = s.scalar(select(func.count()).select_from(Member).where(Member.family_id == family.id, Member.active.is_(True), Member.decision_maker.is_(True)))
        return result(f'{family.name}\n当前成员：{actor.name}\n孩子：'+ '、'.join(c.name for c in children)+f'\n已绑定决策成员：{count} 位；长期规则需两位分别批准。\n支持明确指令与常见主题的自然语言记事；管理员可发送“设备列表”查看已配置的灯具和风扇；设备控制需单独配置。')
    if command == '记录事件':
        name, topic, fact = fields(body, 3)
        child = child_for(s, family, name)
        bounded(topic, 60, '事件类别'); bounded(fact, 1000, '事实描述')
        event = Event(family_id=family.id, child_id=child.id, creator_id=actor.id,
                      topic=topic, fact=fact, created_at=clock)
        s.add(event); s.flush(); audit(s, family, actor, 'event_proposed', f'E{event.id}')
        return result(f'待确认 E{event.id}｜{child.name}｜{topic}\n{fact}\n记录时间：{clock.astimezone(TZ):%m-%d %H:%M}\n发送“确认事件 E{event.id}”入库为已确认事实，或“取消事件 E{event.id}”。', 'event_pending', f'E{event.id}')
    if command in ('确认事件','取消事件'):
        event = owned(s, Event, family, body, 'E')
        if event.creator_id != actor.id:
            raise DomainError('请由事件记录人确认或取消，避免替他人确认事实。')
        if event.status != 'pending_confirmation':
            return result(f'E{event.id} 当前状态：{event.status}，未重复处理。')
        if command == '取消事件':
            event.status = 'cancelled'; audit(s, family, actor, 'event_cancelled', f'E{event.id}')
            return result(f'E{event.id} 已取消。', 'event_cancelled', f'E{event.id}')
        event.status = 'confirmed'; event.confirmed_at = clock
        rule = active_rule(s, family, event.child_id, event.topic, clock)
        event.rule_id = rule.id if rule else None
        audit(s, family, actor, 'event_confirmed', f'E{event.id}')
        if rule and rule.priority in ('P0','P1'):
            task = create_task(s, family, actor, event.child_id, f'复核{event.topic}：{event.fact}'[:500],
                               0 if rule.priority == 'P0' else 24, clock, event, rule.priority)
            suffix = '\nP0 请按已确认规则立即现场处理，不等待系统响应。' if rule.priority=='P0' else ''
            return result(f'E{event.id} 已确认；匹配 R{rule.id}（{rule.priority}），已生成 T{task.id}。{suffix}', 'event_confirmed', f'E{event.id}')
        note = '匹配 P2，自主处理，不自动升级。' if rule else '未匹配已生效规则，未自动分级或升级。'
        return result(f'E{event.id} 已确认。{note}\n需要跟进可发送“生成待办 E{event.id} | 跟进内容 | 24”。', 'event_confirmed', f'E{event.id}')
    if command in ('新建待办','生成待办'):
        subject, title, hours = fields(body, 3)
        hours = parse_hours(hours); bounded(title,500,'任务内容')
        event = None
        if command == '生成待办':
            event = owned(s, Event, family, subject, 'E')
            if event.status != 'confirmed':
                raise DomainError('请先由记录人确认该事件。')
            existing = s.scalar(select(Task).where(Task.event_id==event.id))
            if existing:
                return result(f'该事件已有 T{existing.id}，未重复创建。', 'task_existing', f'T{existing.id}')
            child_id = event.child_id
        else:
            child_id = child_for(s,family,subject).id
        task = create_task(s,family,actor,child_id,title,hours,clock,event)
        assignee = s.get(Member, task.assignee_id)
        return result(f'已创建 T{task.id}：{title}\n负责人：{assignee.name}\n截止：{task.due_at.astimezone(TZ):%m-%d %H:%M}\n当前通过“待办”查询，尚无主动推送。', 'task_created', f'T{task.id}')
    if command == '完成任务':
        task = owned(s,Task,family,body,'T')
        if task.assignee_id != actor.id and actor.role != 'admin':
            raise DomainError('请由任务负责人完成该任务。')
        if task.status == 'done':
            return result(f'T{task.id} 已完成，未重复处理。')
        task.status='done'; task.completed_at=clock
        audit(s,family,actor,'task_completed',f'T{task.id}')
        return result(f'T{task.id} 已完成。', 'task_completed',f'T{task.id}')
    if text in ('今日记录','今日待办','待办'):
        midnight = clock.astimezone(TZ).replace(hour=0,minute=0,second=0,microsecond=0)
        if text == '今日记录':
            events = s.scalars(select(Event).where(Event.family_id==family.id,Event.created_at>=midnight,Event.created_at<midnight+timedelta(days=1)).order_by(Event.id.desc()).limit(20)).all()
            names={'pending_confirmation':'待确认','confirmed':'已确认','cancelled':'已取消'}
            lines=[f'E{e.id}｜{names.get(e.status,e.status)}｜{s.get(Child,e.child_id).name}｜{e.topic}：{e.fact[:100]}' for e in events]
        else:
            query=select(Task).where(Task.family_id==family.id,Task.status.in_(['open','overdue']))
            if text=='今日待办': query=query.where(Task.due_at<midnight+timedelta(days=1))
            tasks=s.scalars(query.order_by(Task.due_at,Task.id).limit(20)).all()
            lines=[f'T{t.id}｜{"已逾期" if t.due_at<clock else "待处理"}｜{t.title[:100]}｜{t.due_at.astimezone(TZ):%m-%d %H:%M}' for t in tasks]
        return result(text+'（最多20条）\n'+('\n'.join(lines) if lines else '暂无记录。'))
    if text in ('规则','查询规则','规则草案'):
        query=select(Rule).where(Rule.family_id==family.id)
        if text=='规则草案': query=query.where(Rule.status=='pending_approval')
        else: query=query.where(Rule.status=='active',or_(Rule.expires_at.is_(None),Rule.expires_at>clock))
        rules=s.scalars(query.order_by(Rule.id.desc()).limit(20)).all()
        lines=[f'R{r.id} v{r.version}｜{r.priority}｜{s.get(Child,r.child_id).name}｜{r.topic}：{r.content[:180]}'+(f'（临时至{r.expires_at.astimezone(TZ):%m-%d %H:%M}）' if r.temporary else '') for r in rules]
        return result(text+'（最多20条；临时规则有效期内优先于同类别长期标准）\n'+('\n'.join(lines) if lines else '暂无。尚未批准的草案不会用于事件分级。'))
    if command in ('规则草案','临时规则','修订规则'):
        temporary=command=='临时规则'; expires=None; previous=None
        if command=='修订规则':
            rid,content=fields(body,2); previous=owned(s,Rule,family,rid,'R')
            if previous.temporary:
                raise DomainError('临时规则请通过“临时规则”指令重新指定截止时间。')
            child=s.get(Child,previous.child_id); priority=previous.priority; topic=previous.topic
        elif temporary:
            decision(actor)
            priority,name,topic,expiry,content=fields(body,5); child=child_for(s,family,name)
            if priority!='P1': raise DomainError('直接生效的临时调整仅支持 P1；P0 请提交规则草案共同批准。')
            try: expires=datetime.strptime(expiry,'%Y-%m-%d %H:%M').replace(tzinfo=TZ)
            except ValueError: raise DomainError('截止时间格式：2026-12-31 20:00（北京时间）。')
            if expires<=clock: raise DomainError('截止时间必须晚于当前时间。')
            p0=s.scalar(select(Rule).where(Rule.family_id==family.id,Rule.child_id==child.id,Rule.topic==topic,Rule.priority=='P0',Rule.status.in_(['active','pending_approval'])).limit(1))
            if p0: raise DomainError('同类别已有 P0 规则或草案，临时 P1 调整不会覆盖它。')
        else:
            priority,name,topic,content=fields(body,4); child=child_for(s,family,name)
        if priority not in ('P0','P1','P2'): raise DomainError('等级只能为 P0、P1 或 P2。')
        bounded(topic,60,'规则类别'); bounded(content,1000,'规则内容')
        if not temporary:
            previous=s.scalar(select(Rule).where(Rule.family_id==family.id,Rule.child_id==child.id,Rule.topic==topic,Rule.temporary.is_(False)).order_by(Rule.version.desc(),Rule.id.desc()).limit(1))
        rule=Rule(family_id=family.id,child_id=child.id,creator_id=actor.id,topic=topic,content=content,priority=priority,
                  temporary=temporary,status='active' if temporary else 'pending_approval',expires_at=expires,
                  root_id=previous.root_id if previous else None,version=previous.version+1 if previous else 1,created_at=clock)
        s.add(rule); s.flush()
        if rule.root_id is None: rule.root_id=rule.id
        if temporary:
            old=s.scalars(select(Rule).where(Rule.family_id==family.id,Rule.child_id==child.id,Rule.topic==topic,Rule.temporary.is_(True),Rule.status=='active',Rule.id!=rule.id)).all()
            for r in old:r.status='superseded'
        audit(s,family,actor,'temporary_rule_activated' if temporary else 'rule_proposed',f'R{rule.id}')
        suffix=f'临时生效至{expires.astimezone(TZ):%Y-%m-%d %H:%M}。' if temporary else f'待两位不同决策成员分别发送“批准规则 R{rule.id}”；尚未生效。'
        return result(f'R{rule.id} v{rule.version}｜{priority}｜{child.name}｜{topic}\n{content}\n{suffix}', 'rule_created',f'R{rule.id}')
    if command=='批准规则':
        decision(actor); rule=owned(s,Rule,family,body,'R')
        if rule.status!='pending_approval': return result(f'R{rule.id} 当前状态：{rule.status}，未重复批准。')
        latest=s.scalar(select(func.max(Rule.version)).where(Rule.root_id==rule.root_id))
        if rule.version!=latest: raise DomainError('已有更新版本，请批准最新草案；旧版本批准不会生效。')
        if not s.scalar(select(Approval).where(Approval.rule_id==rule.id,Approval.member_id==actor.id)):
            s.add(Approval(rule_id=rule.id,member_id=actor.id,created_at=clock));s.flush()
            audit(s,family,actor,'rule_approved',f'R{rule.id}')
        count=s.scalar(select(func.count()).select_from(Approval).join(Member,Member.id==Approval.member_id).where(Approval.rule_id==rule.id,Member.active.is_(True),Member.decision_maker.is_(True)))
        if count>=2:
            for old in s.scalars(select(Rule).where(Rule.root_id==rule.root_id,Rule.status=='active',Rule.id!=rule.id)).all():old.status='superseded'
            rule.status='active';audit(s,family,actor,'rule_activated',f'R{rule.id}')
        return result(f'R{rule.id} 批准进度：{min(count,2)}/2。'+('已生效。' if rule.status=='active' else '等待另一位决策成员；重复批准不增加票数。'), 'rule_approval',f'R{rule.id}')
    children = s.scalars(select(Child).where(Child.family_id == family.id)).all()
    parser = extract_model if os.getenv('LLM_ENABLED') == '1' else extract
    parsed, clarification = parser(text, children)
    if parsed is None:
        return result(clarification, 'clarification_needed')
    child, topic, fact = parsed
    event = Event(family_id=family.id, child_id=child.id, creator_id=actor.id,
                  topic=topic, fact=fact, created_at=clock)
    s.add(event); s.flush(); audit(s, family, actor, 'event_proposed', f'E{event.id}')
    return result(f'已按原话整理，尚未确认 E{event.id}｜{child.name}｜{topic}\n{fact}\n'
                  f'记录时间：{clock.astimezone(TZ):%m-%d %H:%M}（不是推断的发生时间）\n'
                  f'孩子、主题和原话都正确时，发送“确认事件 E{event.id}”；否则发送“取消事件 E{event.id}”后重新描述。\n'
                  '原话暂存为待确认记录，尚未生成任务。', 'event_pending', f'E{event.id}')


def handle_command(s, data, clock=None):
    clock=clock or now()
    # Per-family transaction lock makes receipt checks and workflow writes atomic,
    # including concurrent callback deliveries from more than one API request.
    family=s.scalar(select(Family).where(Family.conversation_id==data['conversation_id']).with_for_update())
    if not family: raise AccessDenied()
    actor=s.scalar(select(Member).where(Member.family_id==family.id,Member.sender_id==data['sender_id'],Member.active.is_(True)))
    from app.join import applicant_command,apply,admin_command,review
    public=applicant_command(data['text'])
    if not actor and not public: raise AccessDenied()
    key=hashlib.sha256(data['message_id'].encode()).hexdigest()
    fp=hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    receipt=s.scalar(select(Receipt).where(Receipt.family_id==family.id,Receipt.message_key==key))
    if receipt:
        if receipt.fingerprint!=fp: raise IdempotencyConflict()
        return receipt.response
    try:
        # Savepoint ensures even a rejected command cannot leave partial mutations.
        with s.begin_nested():
            if public:
                response=apply(s,family,data['sender_id'],data['text'],clock)
            elif data.get('source') == 'voice':
                from app.assistant import handle
                response=handle(s,family,actor,data['text'],clock,voice=True)
            elif admin_command(data['text']):
                response=review(s,family,actor,data['text'],clock)
            elif all_off_command(data['text']):
                from app.assistant import handle
                response=handle(s,family,actor,data['text'],clock)
            elif device_command(data['text']):
                from app.devices import handle as handle_device
                response=handle_device(s,family,actor,data['text'])
            elif os.getenv('ASSISTANT_ENABLED') == '1':
                from app.assistant import handle
                response=handle(s,family,actor,data['text'],clock)
            else:
                response=dispatch(s,family,actor,data['text'],clock)
    except DomainError as e:
        response=result(str(e),'rejected')
    s.add(Receipt(family_id=family.id,message_key=key,fingerprint=fp,response=response,created_at=clock))
    return response
