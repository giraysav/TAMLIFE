# Copyright (c) 2026 Giray Sav. Tum haklari saklidir. TAMLIFE paneli - izinsiz kopyalanamaz, dagitilamaz.
"""TAM analiz ajani gecmisi (2026-11-29): yz_analiz. Bkz. app/yz.

Revision ID: 0037_yz_analiz
Revises: 0036_devre_trafik_5dk
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0037_yz_analiz"
down_revision: str | Sequence[str] | None = "0036_devre_trafik_5dk"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if "yz_analiz" in sa.inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "yz_analiz",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(120), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("trace", sa.JSON(), nullable=False),
        sa.Column("usage", sa.JSON(), nullable=False),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("mode", sa.String(10), nullable=False),
        sa.Column("duration_s", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_yz_analiz_kullanici", "yz_analiz", ["username", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_yz_analiz_kullanici", table_name="yz_analiz")
    op.drop_table("yz_analiz")
