from alembic import op
revision = '005'
down_revision = '004'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('CREATE TABLE dashboard_settings (family_id INTEGER PRIMARY KEY REFERENCES families(id), value JSONB NOT NULL)')


def downgrade():
    raise RuntimeError('Retain household schedules and settings when rolling back application code.')
