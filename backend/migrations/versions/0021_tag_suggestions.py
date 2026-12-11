"""Suggested tags (feuille de route n° 4, phase 2, lot E).

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-11
"""
import sqlalchemy as sa

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tag_suggestions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("video_id", sa.String(36),
                  sa.ForeignKey("videos.id", ondelete="CASCADE", name="fk_tag_suggestions_video_id"), nullable=False),
        sa.Column("name", sa.String(40), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_tag_suggestions_video_id", "tag_suggestions", ["video_id"])
    op.create_index("uq_tag_suggestions_video_name", "tag_suggestions", ["video_id", sa.text("lower(name)")], unique=True)


def downgrade() -> None:
    op.drop_index("uq_tag_suggestions_video_name", table_name="tag_suggestions")
    op.drop_index("ix_tag_suggestions_video_id", table_name="tag_suggestions")
    op.drop_table("tag_suggestions")
