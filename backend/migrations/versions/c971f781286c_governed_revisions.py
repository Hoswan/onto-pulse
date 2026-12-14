"""governed revisions task identities and evaluation scope

Revision ID: c971f781286c
Revises: dc86946a1f65
Create Date: 2026-12-12 17:21:52.847152
"""

from collections.abc import Sequence

import pgvector.sqlalchemy  # noqa: F401
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c971f781286c"
down_revision: str | Sequence[str] | None = "dc86946a1f65"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_revisions",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("ontology_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["ontology_id"], ["ontologies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ontology_id", "version", name="uq_ontology_revision"),
    )
    op.alter_column(
        "agent_runtimes",
        "cli_command",
        existing_type=sa.VARCHAR(length=128),
        type_=sa.Text(),
        existing_nullable=False,
    )
    op.add_column("changesets", sa.Column("task_id", sa.UUID(), nullable=True))
    op.add_column(
        "eval_runs",
        sa.Column("suite_hash", sa.String(length=64), server_default="", nullable=False),
    )
    op.add_column(
        "eval_runs", sa.Column("is_preview", sa.Boolean(), server_default="false", nullable=False)
    )
    op.add_column("eval_runs", sa.Column("task_id", sa.UUID(), nullable=True))
    op.add_column("execution_recipes", sa.Column("ontology_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        "fk_recipe_ontology",
        "execution_recipes",
        "ontologies",
        ["ontology_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.add_column(
        "governed_metrics",
        sa.Column("human_pinned", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("governed_metrics", "human_pinned")
    op.drop_constraint("fk_recipe_ontology", "execution_recipes", type_="foreignkey")
    op.drop_column("execution_recipes", "ontology_id")
    op.drop_column("eval_runs", "task_id")
    op.drop_column("eval_runs", "is_preview")
    op.drop_column("eval_runs", "suite_hash")
    op.drop_column("changesets", "task_id")
    op.alter_column(
        "agent_runtimes",
        "cli_command",
        existing_type=sa.Text(),
        type_=sa.VARCHAR(length=128),
        existing_nullable=False,
    )
    op.drop_table("ontology_revisions")
