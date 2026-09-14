from alembic import op
revision='007'
down_revision='006'
branch_labels=None
depends_on=None

def upgrade():
    op.execute("ALTER TABLE reminders ADD COLUMN delivery_mode VARCHAR(10) NOT NULL DEFAULT 'text'")

def downgrade():
    raise RuntimeError('Retain reminder delivery preferences when rolling back code.')
