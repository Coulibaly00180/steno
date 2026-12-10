"""Related videos (feuille de route n° 4, phase 2): links between videos and the topic of each video.

Revision ID: 0018
Revises: 0017
Create Date: 2026-10-03
"""
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("video_indexes") as batch:
        batch.add_column(sa.Column("centroid", Vector(), nullable=True))
    op.create_table(
        "video_links",
        sa.Column("video_id", sa.String(36), sa.ForeignKey("videos.id", ondelete="CASCADE", name="fk_video_links_video_id"),
                  primary_key=True),
        sa.Column("other_id", sa.String(36), sa.ForeignKey("videos.id", ondelete="CASCADE", name="fk_video_links_other_id"),
                  primary_key=True),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("entity_score", sa.Float(), nullable=False),
        sa.Column("topic_score", sa.Float(), nullable=False),
        sa.Column("same_series", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("shared", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_video_links_other_id", "video_links", ["other_id"])
    op.create_table(
        "video_relation_states",
        sa.Column("video_id", sa.String(36),
                  sa.ForeignKey("videos.id", ondelete="CASCADE", name="fk_video_relation_states_video_id"), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("links", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("video_relation_states")
    op.drop_index("ix_video_links_other_id", table_name="video_links")
    op.drop_table("video_links")
    with op.batch_alter_table("video_indexes") as batch:
        batch.drop_column("centroid")
