from alembic import op

revision='002'
down_revision='001'
branch_labels=None
depends_on=None


def upgrade():
    op.execute('''CREATE TABLE conversations (
        id SERIAL PRIMARY KEY,
        family_id INTEGER NOT NULL REFERENCES families(id),
        member_id INTEGER NOT NULL REFERENCES members(id),
        messages JSONB NOT NULL,
        pending JSONB,
        updated_at TIMESTAMPTZ NOT NULL,
        UNIQUE(family_id,member_id))''')


def downgrade():
    raise RuntimeError('Keep conversation data when rolling back application code.')
