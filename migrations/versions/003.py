"""Persist device status transitions separately from HTTP audit entries."""

from alembic import op
from backend.db import PingEvent

revision = "003"
down_revision = "002"


def upgrade():
    PingEvent.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    raise RuntimeError("Restore a verified backup instead")
