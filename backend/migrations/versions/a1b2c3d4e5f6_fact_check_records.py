"""add fact_check_records table

Revision ID: a1b2c3d4e5f6
Revises: 80848af43cf1
Create Date: 2026-12-21 22:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a1b2c3d4e5f6"
down_revision: str | Sequence[str] | None = "80848af43cf1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fact_check_records",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("investigation_id", sa.UUID(), nullable=False),
        sa.Column("record_id", sa.String(length=64), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["investigation_id"], ["investigations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_id",
            "investigation_id",
            "record_id",
            name="uq_fact_check_records_scope",
        ),
    )
    op.create_index(
        op.f("ix_fact_check_records_investigation_id"),
        "fact_check_records",
        ["investigation_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_fact_check_records_owner_id"),
        "fact_check_records",
        ["owner_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_fact_check_records_owner_id"), table_name="fact_check_records")
    op.drop_index(op.f("ix_fact_check_records_investigation_id"), table_name="fact_check_records")
    op.drop_table("fact_check_records")
