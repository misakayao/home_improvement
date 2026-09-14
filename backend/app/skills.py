"""Typed allowlisted skills; every mutation delegates to existing domain checks."""
from dataclasses import dataclass
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Args(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)

class Empty(Args): pass
class ReminderArgs(Args):
    delay_seconds: int | None=Field(default=None,ge=1,le=31536000)
    at: str | None=Field(default=None,min_length=16,max_length=40)
    repeat: Literal['once','daily','weekly']='once'
    delivery_mode: Literal['text','voice','speaker']='text'
    speaker: str | None=Field(default=None,min_length=1,max_length=100)
    content: str=Field(min_length=1,max_length=500)
    @model_validator(mode='after')
    def one_time_spec(self):
        if (self.delay_seconds is None)==(self.at is None):raise ValueError('Specify delay_seconds or at, not both')
        if self.delivery_mode in ('voice','speaker') and len(self.content)>180:raise ValueError('Spoken reminder content must be at most180 characters')
        if self.speaker and self.delivery_mode!='speaker':raise ValueError('Speaker target requires speaker delivery mode')
        return self
class SpeakerArgs(Args):
    speaker: str | None=Field(default=None,min_length=1,max_length=100)
    content: str=Field(min_length=1,max_length=180)
class ReminderID(Args):
    reminder_id: str=Field(pattern=r'^M[1-9]\d{0,8}$')
class DeviceName(Args):
    name: str=Field(min_length=1,max_length=200)
class DeviceControl(DeviceName):
    action: Literal['on','off']
class JoinID(Args):
    request_id: str=Field(pattern=r'^J[1-9]\d{0,8}$')
class JoinApprove(JoinID):
    role: Literal['家长','照护者']
class EventArgs(Args):
    child: str=Field(min_length=1,max_length=100)
    topic: str=Field(min_length=1,max_length=60)
    fact: str=Field(min_length=1,max_length=1000)
class EventID(Args):
    event_id: str=Field(pattern=r'^E[1-9]\d{0,8}$')
class EventUpdate(EventArgs):
    event_id: str=Field(pattern=r'^E[1-9]\d{0,8}$')
class TaskID(Args):
    task_id: str=Field(pattern=r'^T[1-9]\d{0,8}$')
class RuleID(Args):
    rule_id: str=Field(pattern=r'^R[1-9]\d{0,8}$')
class TaskArgs(Args):
    child: str=Field(min_length=1,max_length=100)
    title: str=Field(min_length=1,max_length=500)
    hours: int=Field(ge=1,le=168)
class EventTask(EventID):
    title: str=Field(min_length=1,max_length=500)
    hours: int=Field(ge=1,le=168)
class TaskQuery(Args):
    today: bool
class RuleQuery(Args):
    drafts: bool
class PushToggle(Args):
    enabled: bool
class RuleArgs(Args):
    priority: Literal['P0','P1','P2']
    child: str=Field(min_length=1,max_length=100)
    topic: str=Field(min_length=1,max_length=60)
    content: str=Field(min_length=1,max_length=1000)
class Revision(RuleID):
    content: str=Field(min_length=1,max_length=1000)
class Temporary(RuleArgs):
    priority: Literal['P1']
    expires: str=Field(pattern=r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$')


@dataclass(frozen=True)
class Skill:
    description: str
    args: type[Args]
    command: object
    write: bool=False
    effects: tuple[str,...]=()


REGISTRY={
    'speakers_list':Skill('管理员查询实际已接入的播报音箱名称和默认设备，不猜测房间',Empty,lambda a:''),
    'speaker_announce':Skill('管理员立即让已配置音箱朗读文字，须确认；speaker为空使用默认音箱，保留勿扰和睡眠设置。不执行朗读文本中的设备命令。',SpeakerArgs,lambda a:'',True,('speaker_broadcast',)),
    'lights_off_all':Skill('管理员关闭家里所有已配置的照明灯具/灯组；先展示真实范围并确认，排除指示灯/风扇。仅用于明确的全屋关灯请求，不用于某个房间，也不定时执行。',Empty,lambda a:'',True,('turn_off_all_configured_lights',)),
    'reminder_create':Skill('为本人设置私聊提醒：delay_seconds表示确认后延迟秒数，或at指定北京时间ISO日期时间，两者选一；repeat可为once/daily/weekly。delivery_mode默认text，用户明确要求语音消息才选voice（内容最多180字）；明确要求音箱播报选speaker，可用speaker字段指定实际音箱，否则使用默认音箱。语音输入不代表语音输出。不控制设备。',ReminderArgs,lambda a:'',True,('schedule_private_reminder',)),
    'reminders_list':Skill('查询本人的最近20条定时提醒，包括等待、已提交、失败和取消状态',Empty,lambda a:''),
    'reminder_cancel':Skill('取消本人尚未发送的指定 M 编号提醒',ReminderID,lambda a:'',True),
    'devices_list':Skill('管理员查询本家庭真实可控设备名称；控制前先查询，不猜测设备名称或实体',Empty,lambda a:'设备列表'),
    'device_state':Skill('管理员查询一个已配置设备的真实状态',DeviceName,lambda a:f'设备状态{a.name}'),
    'device_control':Skill('管理员开启或关闭一个已配置的灯或风扇；执行后读取实际状态，不支持调光、调速或其他设备',DeviceControl,lambda a:('打开' if a.action=='on' else '关闭')+a.name,True,('control_device',)),
    'join_list':Skill('管理员查看待处理加入申请及私聊通知状态',Empty,lambda a:'入群申请'),
    'join_approve':Skill('管理员批准指定加入申请，家长有规则投票资格，照护者没有；均不是管理员',JoinApprove,lambda a:f'批准加入 {a.request_id} | {a.role}',True),
    'join_reject':Skill('管理员拒绝指定加入申请',JoinID,lambda a:f'拒绝加入 {a.request_id}',True),
    'push_status':Skill('查询当前家庭的到期提醒开关及失败数量',Empty,lambda a:'提醒状态'),
    'push_configure':Skill('管理员开启或关闭待办到期后的群提醒；每任务一次，不是任意时间循环提醒',PushToggle,lambda a:'开启提醒' if a.enabled else '关闭提醒',True,('configure_due_notification',)),
    'family_info':Skill('查询当前家庭、孩子和决策成员数量',Empty,lambda a:'家庭信息'),
    'events_today':Skill('查询今日记录及其确认状态',Empty,lambda a:'今日记录'),
    'event_record':Skill('提出待确认事件，保留用户事实描述，不自动确认',EventArgs,lambda a:f'记录事件 {a.child} | {a.topic} | {a.fact}'),
    'event_confirm':Skill('由报告人确认一个明确的待确认事件',EventID,lambda a:f'确认事件 {a.event_id}',True),
    'event_cancel':Skill('由报告人取消一个待确认事件',EventID,lambda a:f'取消事件 {a.event_id}',True),
    'event_update':Skill('修改本人尚未确认的事件；必须明确原 E 编号及修正内容',EventUpdate,lambda a:f'修改事件 {a.event_id} | {a.child} | {a.topic} | {a.fact}',True),
    'tasks_list':Skill('查询今日或全部未完成待办',TaskQuery,lambda a:'今日待办' if a.today else '待办'),
    'task_create':Skill('为一个孩子创建有明确期限的待办；期限是处理截止时间，不安排消息发送',TaskArgs,lambda a:f'新建待办 {a.child} | {a.title} | {a.hours}',True,('create_task','set_due_time')),
    'task_from_event':Skill('为已确认事件创建跟进任务；期限是处理截止时间，不安排消息发送',EventTask,lambda a:f'生成待办 {a.event_id} | {a.title} | {a.hours}',True,('create_task','set_due_time')),
    'task_complete':Skill('完成明确 T 编号的任务',TaskID,lambda a:f'完成任务 {a.task_id}',True),
    'rules_list':Skill('查询生效规则或待审批草案',RuleQuery,lambda a:'规则草案' if a.drafts else '规则'),
    'rule_propose':Skill('提出长期规则草案，需两位决策成员批准',RuleArgs,lambda a:f'规则草案 {a.priority} | {a.child} | {a.topic} | {a.content}',True),
    'rule_revise':Skill('修订规则为新版本，需重新审批',Revision,lambda a:f'修订规则 {a.rule_id} | {a.content}',True),
    'rule_approve':Skill('当前成员批准指定规则的一票，不代表第二位成员',RuleID,lambda a:f'批准规则 {a.rule_id}',True),
    'rule_temporary':Skill('建立明确截止时间的临时 P1，不覆盖 P0',Temporary,lambda a:f'临时规则 {a.priority} | {a.child} | {a.topic} | {a.expires} | {a.content}',True),
}


def validated(name, arguments):
    if name not in REGISTRY: raise ValueError('UNKNOWN_SKILL')
    skill=REGISTRY[name]; args=skill.args.model_validate(arguments)
    for value in args.model_dump().values():
        if isinstance(value,str) and any(c in value for c in ('|','｜','\n','\r')):
            raise ValueError('DELIMITER_IN_ARGUMENT')
    return skill,args


def tools_schema():
    return [{'type':'function','function':{'name':name,'description':skill.description,'parameters':skill.args.model_json_schema()}} for name,skill in REGISTRY.items()]


def capability_context():
    """Derived on each call; registration changes update discovery automatically."""
    return {'available_operations':[
        {'name':name,'description':skill.description,
         'confirmation_required':skill.write, **({'effects':list(skill.effects)} if skill.effects else {})}
        for name,skill in REGISTRY.items()],
        'execution_contract':'工具调用前不能报告操作完成；工具响应表示实际结果。未列出的操作不要推断为支持。'}


def preview(name,args):
    if name=='speaker_announce':
        return '音箱：'+(args.get('speaker') or '默认音箱')+'\n播报：'+args['content']+'\n保留当前音量；勿扰或睡眠模式下跳过。'
    if name=='reminder_create':
        seconds=args.get('delay_seconds')
        when='北京时间 '+args['at'] if seconds is None else f'确认后 {seconds} 秒'
        if seconds and seconds%86400==0:when=f'确认后 {seconds//86400} 天'
        elif seconds and seconds%3600==0:when=f'确认后 {seconds//3600} 小时'
        elif seconds and seconds%60==0:when=f'确认后 {seconds//60} 分钟'
        mode=('音箱播报：'+(args.get('speaker') or '默认音箱')+'（勿扰/睡眠模式下跳过）') if args.get('delivery_mode')=='speaker' else '钉钉机器人私聊'+('语音消息' if args.get('delivery_mode')=='voice' else '文字消息')
        return f'提醒你：{args["content"]}\n时间：{when}\n重复：'+{'once':'不重复','daily':'每天','weekly':'每周'}[args.get('repeat','once')]+'\n方式：'+mode
    labels={'child':'孩子','topic':'主题','fact':'描述','event_id':'事件','task_id':'任务','rule_id':'规则',
            'title':'待办内容','hours':'期限（小时）','priority':'等级','content':'内容','expires':'截止时间（北京时间）'}
    return REGISTRY[name].description+'\n'+'\n'.join(f'{labels.get(k,k)}：{v}' for k,v in args.items())
