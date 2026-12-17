"""Record the trading board's settlement currency separately from the price currency."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("instrument_snapshots", sa.Column("settlement_currency", sa.CHAR(3)))


def downgrade():
    op.drop_column("instrument_snapshots", "settlement_currency")
