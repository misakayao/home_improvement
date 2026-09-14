from alembic import op
revision='011'
down_revision='010'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('CREATE TABLE IF NOT EXISTS agent_memories (family_id INTEGER PRIMARY KEY REFERENCES families(id),value JSONB NOT NULL,updated_at TIMESTAMPTZ NOT NULL DEFAULT now())')

def downgrade():
    raise RuntimeError('Preserve explicitly supplied household memories during code rollback.')
