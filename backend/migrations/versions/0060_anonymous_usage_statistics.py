"""Anonymous usage statistics opt-out and metadata columns (#1540).

Adds three install-wide columns to ``organizations``:

- ``telemetry_enabled`` — opt-out flag, True by default once first-run setup
  completes. Nothing is ever sent before an Organization row exists.
- ``telemetry_install_id`` — random local UUIDv4 used only to deduplicate
  periodic snapshots on the collector. Cleared when the operator opts out so
  opting back in later starts with a fresh anonymous identifier.
- ``telemetry_last_sent_at`` — ISO 8601 UTC timestamp of the last successful
  snapshot send, shown in the in-app payload preview.

Revision ID: 0060_anonymous_usage_statistics
Revises: 0059_racer_photo_originals_and_edits
Create Date: 2026-12-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0060_anonymous_usage_statistics"
down_revision: str | Sequence[str] | None = "0059_racer_photo_originals_and_edits"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add telemetry columns to organizations."""
    with op.batch_alter_table("organizations", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "telemetry_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.true(),
            )
        )
        batch_op.add_column(
            sa.Column("telemetry_install_id", sa.String(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("telemetry_last_sent_at", sa.String(), nullable=True)
        )


def downgrade() -> None:
    """Drop telemetry columns from organizations."""
    with op.batch_alter_table("organizations", schema=None) as batch_op:
        batch_op.drop_column("telemetry_last_sent_at")
        batch_op.drop_column("telemetry_install_id")
        batch_op.drop_column("telemetry_enabled")
