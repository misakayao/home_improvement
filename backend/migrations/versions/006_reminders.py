from alembic import op
revision='006'
down_revision='005'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('''CREATE TABLE reminders (
        id SERIAL PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
        member_id INTEGER NOT NULL REFERENCES members(id), content VARCHAR(500) NOT NULL,
        repeat VARCHAR(10) NOT NULL DEFAULT 'once',
        due_at TIMESTAMPTZ NOT NULL, status VARCHAR(20) NOT NULL DEFAULT 'pending',
        attempts INTEGER NOT NULL DEFAULT 0, available_at TIMESTAMPTZ NOT NULL,
        sent_at TIMESTAMPTZ, error_code VARCHAR(100))''')
    op.execute('CREATE INDEX reminders_status_due ON reminders(status,due_at)')

def downgrade():
    raise RuntimeError('Keep saved reminders when rolling back application code.')
