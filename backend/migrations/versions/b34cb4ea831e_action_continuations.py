"""Durable opt-in action continuations and explicit MCP delegation."""

import sqlalchemy as sa
from alembic import op

revision = "b34cb4ea831e"
down_revision = "8dff52435895"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table, name in (("grant_profiles", "mcp_actions"), ("action_requests", "resume")):
        op.add_column(
            table, sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false())
        )
    op.create_index(
        "ix_action_resume",
        "action_requests",
        ["created_at"],
        postgresql_where=sa.text("resume AND state = 'approved'"),
    )


def downgrade() -> None:
    op.drop_index("ix_action_resume", table_name="action_requests")
    op.drop_column("action_requests", "resume")
    op.drop_column("grant_profiles", "mcp_actions")
