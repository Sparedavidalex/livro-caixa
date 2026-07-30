"""add ai provider selection"""
from alembic import op
import sqlalchemy as sa
revision="0005_ai_provider"
down_revision="0004_goals"
def upgrade():
    op.add_column("users",sa.Column("ai_provider",sa.String(20),server_default="groq",nullable=False))
    op.add_column("users",sa.Column("ai_model",sa.String(100),server_default="openai/gpt-oss-20b",nullable=False))
def downgrade():
    op.drop_column("users","ai_model");op.drop_column("users","ai_provider")
