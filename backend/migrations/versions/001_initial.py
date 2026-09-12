"""Frozen initial schema; upgrades do not depend on future ORM model changes."""
from pathlib import Path
from alembic import op

revision = '001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    sql = (Path(__file__).parent / '001_schema.sql').read_text()
    for statement in sql.split(';'):
        if statement.strip():
            op.execute(statement)


def downgrade():
    # Destructive downgrades are deliberately not part of application rollback.
    raise RuntimeError('Restore a verified backup for schema rollback; preserve data by stopping services.')
