"""Spaced review of the quiz questions (feuille de route n° 4, phase 3, lot B).

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-11
"""
import sqlalchemy as sa

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("quiz_questions", sa.Column("reviews", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("quiz_questions", sa.Column("streak", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("quiz_questions", sa.Column("lapses", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("quiz_questions", sa.Column("due_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("quiz_questions", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_quiz_questions_due_at", "quiz_questions", ["due_at"])


def downgrade() -> None:
    op.drop_index("ix_quiz_questions_due_at", table_name="quiz_questions")
    for column in ("reviewed_at", "due_at", "lapses", "streak", "reviews"):
        op.drop_column("quiz_questions", column)
