from alembic import op
revision='010'
down_revision='009'
branch_labels=None
depends_on=None

def upgrade():
    op.execute('CREATE TABLE scene_states (family_id INTEGER PRIMARY KEY REFERENCES families(id), data JSONB NOT NULL)')

def downgrade():
    raise RuntimeError('Keep household preferences and delivery history during code rollback.')
