from alembic import op
revision='003'
down_revision='002'
branch_labels=None
depends_on=None


def upgrade():
    op.execute('''CREATE TABLE push_policies (
        id SERIAL PRIMARY KEY, family_id INTEGER NOT NULL UNIQUE REFERENCES families(id),
        enabled BOOLEAN NOT NULL, enabled_at TIMESTAMPTZ NOT NULL)''')
    op.execute('''CREATE TABLE notifications (
        id SERIAL PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
        task_id INTEGER NOT NULL UNIQUE REFERENCES tasks(id),status VARCHAR(20) NOT NULL,
        attempts INTEGER NOT NULL, available_at TIMESTAMPTZ NOT NULL,
        sent_at TIMESTAMPTZ, error_code VARCHAR(100))''')


def downgrade():
    raise RuntimeError('Keep notification history when rolling back application code.')
