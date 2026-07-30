"""add transaction entry type"""
from alembic import op
import sqlalchemy as sa

revision = "0002_transaction_entry_type"
down_revision = "0001_initial"

def upgrade():
    op.add_column("transactions", sa.Column("entry_type", sa.String(10), server_default="expense", nullable=False))

def downgrade():
    op.drop_column("transactions", "entry_type")
