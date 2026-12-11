"""Quiz of a video (feuille de route n° 4, phase 3, lot A).

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-11
"""
import sqlalchemy as sa

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "quiz_questions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("video_id", sa.String(36),
                  sa.ForeignKey("videos.id", ondelete="CASCADE", name="fk_quiz_questions_video_id"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("choices", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=False),
        sa.Column("start_seconds", sa.Float(), nullable=False),
        sa.Column("end_seconds", sa.Float(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_quiz_questions_video_id", "quiz_questions", ["video_id"])


def downgrade() -> None:
    op.drop_index("ix_quiz_questions_video_id", table_name="quiz_questions")
    op.drop_table("quiz_questions")
