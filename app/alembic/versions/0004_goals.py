"""add financial goals"""
from alembic import op
import sqlalchemy as sa

revision = "0004_goals"
down_revision = "0003_password_reset"

def upgrade():
    op.create_table("goals", sa.Column("id", sa.Integer, primary_key=True), sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False), sa.Column("title", sa.String(160), nullable=False), sa.Column("target_amount", sa.Numeric(12, 2), nullable=False), sa.Column("current_amount", sa.Numeric(12, 2), server_default="0", nullable=False), sa.Column("target_date", sa.Date), sa.Column("status", sa.String(20), server_default="active", nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")), sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")))
    op.create_table("goal_insights", sa.Column("id", sa.Integer, primary_key=True), sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False), sa.Column("goal_id", sa.Integer, sa.ForeignKey("goals.id", ondelete="CASCADE"), nullable=False), sa.Column("content", sa.Text), sa.Column("status", sa.String(20), server_default="pending", nullable=False), sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")))

def downgrade():
    op.drop_table("goal_insights")
    op.drop_table("goals")
