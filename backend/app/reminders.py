"""Durable, requester-only, one-shot private reminders."""
import json
import re
from pathlib import Path
from datetime import datetime,timedelta,timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select,update
from app.models import Reminder,Member,now
from app.dingtalk_push import PushError

def number(value):
    if re.fullmatch(r'\d+(?:\.\d+)?',value):return float(value)
    digits=dict(zip('零一二两三四五六七八九',[0,1,2,2,3,4,5,6,7,8,9]))
    total=part=0
    for ch in value:
        if ch in digits:part=digits[ch]
        elif ch in ('十','百'):total+=(part or 1)*{'十':10,'百':100}[ch];part=0
        else:raise ValueError()
    return total+part

def parse_request(text,clock):
    """Deterministic common timing phrases; other wording uses typed model tools."""
    from app.skills import ReminderArgs
    text=re.sub(r'\s+','',text).rstrip('。！!')
    delivery_mode='text'
    before,sep,after=text.partition('提醒我')
    for suffix,mode in [('用音箱','speaker'),('音箱','speaker'),('用语音','voice'),('语音','voice'),('用文字','text'),('文字','text')]:
        if sep and before.endswith(suffix):
            delivery_mode=mode;text=before[:-len(suffix)]+sep+after;break
    m=re.fullmatch(r'(\d+(?:\.\d+)?|[零一二两三四五六七八九十百]+)(秒钟|秒|分钟|小时|天)(?:之后|以后|后)提醒我(.+)',text)
    if m:
        seconds=number(m[1])*{'秒钟':1,'秒':1,'分钟':60,'小时':3600,'天':86400}[m[2]]
        if seconds!=int(seconds):return None
        return ReminderArgs(delay_seconds=int(seconds),content=m[3],delivery_mode=delivery_mode)
    m=re.fullmatch(r'(今天|明天|后天|今晚|明早|明晚|每天|每日|每周[一二三四五六日天])?(凌晨|早上|上午|中午|下午|晚上)?(\d{1,2}|[零一二两三四五六七八九十]+)(?:点|:|：)(半|\d{1,2}|[零一二两三四五六七八九十]+)?分?提醒我(.+)',text)
    if not m:return None
    day,period,hour,minute,content=m.groups();hour=int(number(hour));minute=30 if minute=='半' else int(number(minute)) if minute else 0
    if not day and not period and hour<=12:return None
    if (period in ('下午','晚上') or day in ('今晚','明晚')) and 1<=hour<=11:hour+=12
    if period=='中午' and 1<=hour<=10:hour+=12
    if period=='凌晨' and hour==12:hour=0
    if hour>23 or minute>59:return None
    local=clock.astimezone(ZoneInfo('Asia/Shanghai'));due=local.replace(hour=hour,minute=minute,second=0,microsecond=0)
    repeat='once'
    if day in ('明天','明早','明晚'):due+=timedelta(days=1)
    elif day=='后天':due+=timedelta(days=2)
    elif day in ('每天','每日'):
        repeat='daily'
        if due<=local:due+=timedelta(days=1)
    elif day and day.startswith('每周'):
        repeat='weekly';weekday='一二三四五六日'.index(day[-1].replace('天','日'))
        due+=timedelta(days=(weekday-local.weekday())%7)
        if due<=local:due+=timedelta(days=7)
    if due<=local:return None
    return ReminderArgs(at=due.isoformat(),content=content,repeat=repeat,delivery_mode=delivery_mode)

def private_ready(sender_id):
    try:
        d=json.loads(Path('/app/dingtalk_settings.json').read_text(encoding='utf-8-sig'))
        return d.get('mode')=='business' and sender_id in d.get('allowed_sender_ids',[])
    except (OSError,ValueError,TypeError):return False

def due_time(args,clock):
    from app.service import DomainError
    if args.delay_seconds is not None:return clock+timedelta(seconds=args.delay_seconds)
    try:
        due=datetime.fromisoformat(args.at)
        if 'T' not in args.at and ' ' not in args.at:raise ValueError()
        if due.tzinfo is None:due=due.replace(tzinfo=ZoneInfo('Asia/Shanghai'))
        due=due.astimezone(timezone.utc)
        if due<=clock:raise ValueError()
        return due
    except (ValueError,TypeError):raise DomainError('提醒时间需要是未来的明确日期和时间，请重新说明。') from None

def perform(s,family,actor,name,args,clock):
    from app.service import result,DomainError,audit
    if not actor.active:raise DomainError('当前成员已停用。')
    if name=='reminder_create':
        speaker=None;speaker_entity=None
        if args.delivery_mode=='speaker':
            if actor.role!='admin':raise DomainError('音箱提醒仅限家庭管理员设置。')
            from app.speakers import resolve
            _,speaker,item=resolve(family.id,args.speaker);speaker_entity=item['notify_entity']
        elif not private_ready(actor.sender_id):raise DomainError('当前账号尚未配置钉钉主动私聊提醒，提醒未创建。')
        due=due_time(args,clock)
        item=Reminder(family_id=family.id,member_id=actor.id,content=args.content,repeat=args.repeat,delivery_mode=args.delivery_mode,speaker=speaker,speaker_entity=speaker_entity,due_at=due,available_at=due)
        s.add(item);s.flush();audit(s,family,actor,'reminder_created',f'M{item.id}')
        frequency={'once':'仅一次','daily':'每天重复','weekly':'每周重复'}[args.repeat]
        mode='语音消息' if item.delivery_mode=='voice' else '文字消息'
        destination='由 '+speaker+' 播报（保留勿扰/睡眠设置）' if speaker else '由机器人私聊发送'+mode
        return result(f'已设置 M{item.id}：提醒你{args.content}（{frequency}）。\n首次 {due.astimezone(ZoneInfo("Asia/Shanghai")):%Y年%m月%d日 %H:%M:%S}，北京时间，{destination}。可说“取消提醒 M{item.id}”。','reminder_created',f'M{item.id}')
    if name=='reminders_list':
        rows=s.scalars(select(Reminder).where(Reminder.family_id==family.id,Reminder.member_id==actor.id).order_by(Reminder.id.desc()).limit(20)).all()
        labels={'pending':'等待提醒','retry':'等待重试','sending':'发送中','sent':'已提交发送接口','cancelled':'已取消','failed':'发送失败','unknown':'发送结果待核实'}
        freq={'once':'一次','daily':'每天','weekly':'每周'}
        modes={'text':'文字','voice':'语音','speaker':'音箱播报'};labels['skipped']='已跳过'
        errors={'SPEAKER_QUIET_MODE':'勿扰/睡眠模式，本次未播报','SPEAKER_OFFLINE':'音箱离线','SPEAKER_CONFIG_CHANGED':'音箱配置已变化','SPEAKER_STATE_UNKNOWN':'音箱状态未知'}
        return result('\n'.join(f'M{x.id} · {x.due_at.astimezone(ZoneInfo("Asia/Shanghai")):%m-%d %H:%M:%S} · {x.content} · {freq[x.repeat]} · {modes[x.delivery_mode]} {x.speaker or ""} · {labels.get(x.status,x.status)}'+(' · '+errors.get(x.error_code,x.error_code) if x.error_code else '') for x in rows) or '你还没有设置提醒。','reminders_list')
    item=s.scalar(select(Reminder).where(Reminder.id==int(args.reminder_id[1:]),Reminder.family_id==family.id,Reminder.member_id==actor.id).with_for_update())
    if not item:raise DomainError('没有找到属于你的这条提醒。')
    if item.status not in ('pending','retry'):raise DomainError('这条提醒已发送、正在发送或已结束，未执行取消。')
    item.status='cancelled';audit(s,family,actor,'reminder_cancelled',args.reminder_id)
    return result('已取消提醒 '+args.reminder_id,'reminder_cancelled',args.reminder_id)

def deliver_reminder(factory,sender,clock=None):
    clock=clock or now()
    with factory.begin() as s:
        s.execute(update(Reminder).where(Reminder.status=='sending',Reminder.available_at<clock).values(status='unknown',error_code='WORKER_INTERRUPTED'))
        item=s.scalar(select(Reminder).where(Reminder.status.in_(['pending','retry']),Reminder.available_at<=clock,Reminder.due_at<=clock).order_by(Reminder.due_at,Reminder.id).with_for_update(skip_locked=True).limit(1))
        if not item:return 'idle'
        member=s.get(Member,item.member_id)
        if not member or not member.active or member.family_id!=item.family_id:
            item.status='cancelled';return 'cancelled'
        if item.delivery_mode=='speaker' and member.role!='admin':
            item.status='cancelled';return 'cancelled'
        if item.delivery_mode!='speaker' and not private_ready(member.sender_id):
            item.status='failed';item.error_code='PRIVATE_NOT_CONFIGURED';return 'failed'
        identifier=item.id;target=member.sender_id;payload=f'⏰ 到时间啦：{item.content}\n提醒 M{item.id}'
        delivery_mode=item.delivery_mode;spoken='到时间啦，提醒你：'+item.content
        family_id=item.family_id;speaker=item.speaker;speaker_entity=item.speaker_entity
        item.status='sending';item.attempts+=1;attempts=item.attempts;item.available_at=clock+timedelta(minutes=5 if delivery_mode=='voice' else 2)
    try:
        if delivery_mode=='speaker':
            from app.speakers import broadcast
            broadcast(family_id,speaker,spoken,expected=speaker_entity)
        elif delivery_mode=='voice':sender.send_private_voice(target,spoken)
        else:sender.send_private(target,payload)
        status,code='sent',None
    except PushError as e:
        status,code=e.kind,e.code
        if status not in ('retry','unknown','failed','skipped'):status='unknown'
        if status=='retry' and attempts>=3:status='failed'
    except Exception:
        status,code='unknown','DELIVERY_UNCERTAIN'
    with factory.begin() as s:
        item=s.get(Reminder,identifier);item.status=status;item.error_code=code
        if status in ('sent','skipped'):
            if status=='sent':item.sent_at=clock
            if item.repeat!='once':
                step=timedelta(days=1 if item.repeat=='daily' else 7)
                item.due_at+=step*max(1,(clock-item.due_at)//step+1)
                item.available_at=item.due_at;item.status='pending';item.attempts=0
        if status=='retry':item.available_at=clock+timedelta(seconds=30)
    return status
