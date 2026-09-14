from alembic import op
revision='008'
down_revision='007'
branch_labels=None
depends_on=None
def upgrade():
    op.execute('ALTER TABLE reminders ADD COLUMN speaker VARCHAR(100), ADD COLUMN speaker_entity VARCHAR(200)')
def downgrade():
    raise RuntimeError('Retain stored speaker destinations when rolling back code.')
