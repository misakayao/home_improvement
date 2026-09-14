from alembic import op
revision='009'
down_revision='008'
branch_labels=None
depends_on=None
def upgrade():
    op.execute('CREATE TABLE voice_captures (id SERIAL PRIMARY KEY,family_id INTEGER NOT NULL REFERENCES families(id),request_id VARCHAR(36) NOT NULL,fingerprint VARCHAR(64) NOT NULL,items JSONB NOT NULL,created_at TIMESTAMPTZ NOT NULL,UNIQUE(family_id,request_id))')
def downgrade():
    raise RuntimeError('Retain automatically recorded tasks during code rollback.')
