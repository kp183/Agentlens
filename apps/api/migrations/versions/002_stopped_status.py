"""Allow deliberate stopped status on spans and traces."""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint("ck_spans_status", "spans", type_="check")
    op.create_check_constraint(
        "ck_spans_status", "spans", "status IN ('running', 'success', 'error', 'stopped')"
    )
    op.drop_constraint("ck_traces_status", "traces", type_="check")
    op.create_check_constraint(
        "ck_traces_status", "traces", "status IN ('running', 'success', 'error', 'stopped')"
    )


def downgrade() -> None:
    op.execute("UPDATE spans SET status = 'error' WHERE status = 'stopped'")
    op.execute("UPDATE traces SET status = 'error' WHERE status = 'stopped'")
    op.drop_constraint("ck_spans_status", "spans", type_="check")
    op.create_check_constraint("ck_spans_status", "spans", "status IN ('running', 'success', 'error')")
    op.drop_constraint("ck_traces_status", "traces", type_="check")
    op.create_check_constraint("ck_traces_status", "traces", "status IN ('running', 'success', 'error')")
