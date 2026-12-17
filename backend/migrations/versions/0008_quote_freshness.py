"""Store the market reference and age of a MOEX snapshot.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("instrument_snapshots", sa.Column("market_reference_date", sa.Date()))
    op.add_column("instrument_snapshots", sa.Column("quote_lag_sessions", sa.SmallInteger()))
    op.add_column("instrument_snapshots", sa.Column("quote_fallback_reason", sa.String(20)))


def downgrade():
    op.drop_column("instrument_snapshots", "quote_fallback_reason")
    op.drop_column("instrument_snapshots", "quote_lag_sessions")
    op.drop_column("instrument_snapshots", "market_reference_date")
