"""« Chercher plus de connexions » (feuille de route n° 4, phase 2): a video's entities read in smaller blocks.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-11
"""
import sqlalchemy as sa

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("video_entity_states") as batch:
        batch.add_column(sa.Column("deep", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("video_entity_states") as batch:
        batch.drop_column("deep")
