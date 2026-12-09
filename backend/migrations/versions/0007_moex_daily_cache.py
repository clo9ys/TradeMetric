"""Direct MOEX snapshots and shared daily CBR batches.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_constraint(
        op.f("ck_instrument_snapshots_source"), "instrument_snapshots", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_instrument_snapshots_source"),
        "instrument_snapshots",
        "source IN ('cbonds', 'rudata', 'demo', 'csv', 'moex')",
    )
    op.add_column("instrument_snapshots", sa.Column("settlement_date", sa.Date(), nullable=True))
    op.add_column("instrument_snapshots", sa.Column("board_id", sa.String(20), nullable=True))
    op.create_index(
        "ix_instrument_snapshots_lookup", "instrument_snapshots", ["isin", "source", "fetched_at"]
    )
    op.add_column("calculations", sa.Column("market_date", sa.Date(), nullable=True))
    op.create_table(
        "fx_rate_batches",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("requested_date", sa.Date(), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rate_count", sa.Integer(), nullable=False),
        sa.UniqueConstraint("source", "requested_date"),
        sa.CheckConstraint(
            "effective_date <= requested_date", name=op.f("ck_fx_rate_batches_effective_not_future")
        ),
        sa.CheckConstraint("rate_count > 0", name=op.f("ck_fx_rate_batches_rate_count_positive")),
    )
    op.add_column("fx_rate_snapshots", sa.Column("batch_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_fx_rate_snapshots_batch_id_fx_rate_batches"),
        "fx_rate_snapshots",
        "fx_rate_batches",
        ["batch_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index("ix_fx_rate_snapshots_batch_id", "fx_rate_snapshots", ["batch_id"])
    op.create_unique_constraint(
        op.f("uq_fx_rate_snapshots_batch_id_currency"),
        "fx_rate_snapshots",
        ["batch_id", "currency"],
    )
    op.create_table(
        "market_day_contexts",
        sa.Column("id", sa.Uuid(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("requested_date", sa.Date(), nullable=False),
        sa.Column("market_date", sa.Date(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("source", "requested_date"),
        sa.CheckConstraint(
            "market_date <= requested_date", name=op.f("ck_market_day_contexts_market_not_future")
        ),
    )


def downgrade():
    # При moex-снимках откат остановится до удаления данных и таблиц.
    op.drop_constraint(
        op.f("ck_instrument_snapshots_source"), "instrument_snapshots", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_instrument_snapshots_source"),
        "instrument_snapshots",
        "source IN ('cbonds', 'rudata', 'demo', 'csv')",
    )
    op.drop_table("market_day_contexts")
    op.drop_constraint(
        op.f("uq_fx_rate_snapshots_batch_id_currency"), "fx_rate_snapshots", type_="unique"
    )
    op.drop_index("ix_fx_rate_snapshots_batch_id", "fx_rate_snapshots")
    op.drop_constraint(
        op.f("fk_fx_rate_snapshots_batch_id_fx_rate_batches"),
        "fx_rate_snapshots",
        type_="foreignkey",
    )
    op.drop_column("fx_rate_snapshots", "batch_id")
    op.drop_table("fx_rate_batches")
    op.drop_column("calculations", "market_date")
    op.drop_index("ix_instrument_snapshots_lookup", "instrument_snapshots")
    op.drop_column("instrument_snapshots", "board_id")
    op.drop_column("instrument_snapshots", "settlement_date")
