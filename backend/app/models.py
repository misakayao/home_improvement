from datetime import datetime, timezone
from sqlalchemy import String, Text, Integer, Boolean, DateTime, ForeignKey, UniqueConstraint, CheckConstraint, Index
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class SceneState(Base):
    __tablename__ = 'scene_states'
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'), primary_key=True)
    data: Mapped[dict] = mapped_column(JSONB, default=dict)


class VoiceCapture(Base):
    __tablename__='voice_captures'
    __table_args__=(UniqueConstraint('family_id','request_id'),)
    id: Mapped[int]=mapped_column(primary_key=True)
    family_id: Mapped[int]=mapped_column(ForeignKey('families.id'))
    request_id: Mapped[str]=mapped_column(String(36))
    fingerprint: Mapped[str]=mapped_column(String(64))
    items: Mapped[list]=mapped_column(JSONB,default=list)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),default=now)


class DashboardSetting(Base):
    __tablename__ = 'dashboard_settings'
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'), primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, default=dict)


class Family(Base):
    __tablename__ = 'families'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    conversation_id: Mapped[str] = mapped_column(String(200), unique=True)


class Member(Base):
    __tablename__ = 'members'
    __table_args__ = (UniqueConstraint('family_id','sender_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    sender_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(20), default='caregiver')
    decision_maker: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Child(Base):
    __tablename__ = 'children'
    __table_args__ = (UniqueConstraint('family_id','name'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    name: Mapped[str] = mapped_column(String(100))
    aliases: Mapped[list] = mapped_column(JSONB, default=list)


class Rule(Base):
    __tablename__ = 'rules'
    __table_args__ = (UniqueConstraint('root_id','version'), CheckConstraint("priority IN ('P0','P1','P2')"), Index('rules_family_child_topic','family_id','child_id','topic'))
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    child_id: Mapped[int] = mapped_column(ForeignKey('children.id'))
    creator_id: Mapped[int] = mapped_column(ForeignKey('members.id'))
    root_id: Mapped[int | None] = mapped_column(ForeignKey('rules.id'), nullable=True)
    version: Mapped[int] = mapped_column(default=1)
    topic: Mapped[str] = mapped_column(String(60))
    content: Mapped[str] = mapped_column(Text)
    priority: Mapped[str] = mapped_column(String(2))
    temporary: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(30), default='pending_approval')
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Approval(Base):
    __tablename__ = 'approvals'
    __table_args__ = (UniqueConstraint('rule_id','member_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(ForeignKey('rules.id'))
    member_id: Mapped[int] = mapped_column(ForeignKey('members.id'))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Event(Base):
    __tablename__ = 'events'
    __table_args__ = (Index('events_family_created','family_id','created_at'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    child_id: Mapped[int] = mapped_column(ForeignKey('children.id'))
    creator_id: Mapped[int] = mapped_column(ForeignKey('members.id'))
    rule_id: Mapped[int | None] = mapped_column(ForeignKey('rules.id'), nullable=True)
    topic: Mapped[str] = mapped_column(String(60))
    fact: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default='pending_confirmation')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Task(Base):
    __tablename__ = 'tasks'
    __table_args__ = (Index('tasks_family_status_due','family_id','status','due_at'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    child_id: Mapped[int] = mapped_column(ForeignKey('children.id'))
    assignee_id: Mapped[int] = mapped_column(ForeignKey('members.id'))
    event_id: Mapped[int | None] = mapped_column(ForeignKey('events.id'), nullable=True, unique=True)
    title: Mapped[str] = mapped_column(String(500))
    priority: Mapped[str] = mapped_column(String(2), default='P1')
    status: Mapped[str] = mapped_column(String(20), default='open')
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Receipt(Base):
    __tablename__ = 'command_receipts'
    __table_args__ = (UniqueConstraint('family_id','message_key'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    message_key: Mapped[str] = mapped_column(String(64))
    fingerprint: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Audit(Base):
    __tablename__ = 'audit_log'
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey('members.id'), nullable=True)
    action: Mapped[str] = mapped_column(String(50))
    target: Mapped[str] = mapped_column(String(50))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Conversation(Base):
    __tablename__ = 'conversations'
    __table_args__ = (UniqueConstraint('family_id','member_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    member_id: Mapped[int] = mapped_column(ForeignKey('members.id'))
    messages: Mapped[list] = mapped_column(JSONB, default=list)
    pending: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class JoinRequest(Base):
    __tablename__ = 'join_requests'
    __table_args__ = (UniqueConstraint('family_id','sender_id'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    sender_id: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20),default='pending')
    admin_id: Mapped[int] = mapped_column(ForeignKey('members.id'))
    notice_status: Mapped[str] = mapped_column(String(20),default='pending')
    attempts: Mapped[int] = mapped_column(default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    error_code: Mapped[str | None] = mapped_column(String(100),nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class PushPolicy(Base):
    __tablename__ = 'push_policies'
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'),unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean,default=False)
    enabled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)


class Notification(Base):
    __tablename__ = 'notifications'
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    task_id: Mapped[int] = mapped_column(ForeignKey('tasks.id'),unique=True)
    status: Mapped[str] = mapped_column(String(20),default='pending')
    attempts: Mapped[int] = mapped_column(default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100),nullable=True)


class Reminder(Base):
    __tablename__ = 'reminders'
    __table_args__ = (Index('reminders_status_due','status','due_at'),)
    id: Mapped[int] = mapped_column(primary_key=True)
    family_id: Mapped[int] = mapped_column(ForeignKey('families.id'))
    member_id: Mapped[int] = mapped_column(ForeignKey('members.id'))
    content: Mapped[str] = mapped_column(String(500))
    repeat: Mapped[str] = mapped_column(String(10),default='once')
    delivery_mode: Mapped[str] = mapped_column(String(10),default='text')
    speaker: Mapped[str | None] = mapped_column(String(100),nullable=True)
    speaker_entity: Mapped[str | None] = mapped_column(String(200),nullable=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20),default='pending')
    attempts: Mapped[int] = mapped_column(default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True),nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100),nullable=True)
