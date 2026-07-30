"""add password reset fields"""
from alembic import op
import sqlalchemy as sa

revision = "0003_password_reset"
down_revision = "0002_transaction_entry_type"

def upgrade():
    op.add_column("users", sa.Column("password_reset_hash", sa.String(64), nullable=True))
    op.add_column("users", sa.Column("password_reset_expires_at", sa.DateTime(timezone=True), nullable=True))

def downgrade():
    op.drop_column("users", "password_reset_expires_at")
    op.drop_column("users", "password_reset_hash")
