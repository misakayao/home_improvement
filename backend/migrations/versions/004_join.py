from alembic import op
revision='004'
down_revision='003'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('''CREATE TABLE join_requests (
        id SERIAL PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id),
        sender_id VARCHAR(100) NOT NULL, name VARCHAR(60) NOT NULL,
        status VARCHAR(20) NOT NULL, admin_id INTEGER NOT NULL REFERENCES members(id),
        notice_status VARCHAR(20) NOT NULL, attempts INTEGER NOT NULL,
        available_at TIMESTAMPTZ NOT NULL, error_code VARCHAR(100),
        created_at TIMESTAMPTZ NOT NULL, UNIQUE(family_id,sender_id))''')

def downgrade():
    raise RuntimeError('Retain membership and delivery audit when rolling back code.')
