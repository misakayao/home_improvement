from alembic import op
revision='012'
down_revision='011'
branch_labels=None
depends_on=None
def upgrade():
    op.execute('CREATE TABLE voiceprints (id SERIAL PRIMARY KEY, family_id INTEGER NOT NULL REFERENCES families(id), name VARCHAR(80) NOT NULL, model_id VARCHAR(100) NOT NULL, example VARCHAR(200), templates TEXT NOT NULL, sample_hashes JSONB NOT NULL, labeled BOOLEAN NOT NULL DEFAULT false, enabled BOOLEAN NOT NULL DEFAULT false, created_at TIMESTAMPTZ NOT NULL DEFAULT now(), UNIQUE(family_id,name))')
def downgrade():
    raise RuntimeError('Retain enrolled voiceprints during code rollback; use explicit delete to forget.')
