"""Store the offer date used for fixed-rate risk.

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("instrument_snapshots", sa.Column("offer_date_used", sa.Date()))


def downgrade():
    op.drop_column("instrument_snapshots", "offer_date_used")
