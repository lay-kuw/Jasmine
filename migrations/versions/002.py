"""Independent sensitive-log permissions and explicit deletion requests."""

from alembic import op
import sqlalchemy as sa

revision = "002"
down_revision = "001"


def upgrade():
    connection = op.get_bind()
    for table, column in [
        (
            "users",
            sa.Column("permissions", sa.JSON(), nullable=False, server_default="[]"),
        ),
        ("artifacts", sa.Column("delete_requested_by", sa.String(), nullable=True)),
    ]:
        if column.name not in {
            c["name"] for c in sa.inspect(connection).get_columns(table)
        }:
            op.add_column(table, column)


def downgrade():
    raise RuntimeError("Restore a verified backup instead")
