"""Typed allowlisted skills; every mutation delegates to existing domain checks."""
from dataclasses import dataclass
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Args(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)

class Empty(Args): pass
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
    labels={'child':'孩子','topic':'主题','fact':'描述','event_id':'事件','task_id':'任务','rule_id':'规则',
            'title':'待办内容','hours':'期限（小时）','priority':'等级','content':'内容','expires':'截止时间（北京时间）'}
    return REGISTRY[name].description+'\n'+'\n'.join(f'{labels.get(k,k)}：{v}' for k,v in args.items())
