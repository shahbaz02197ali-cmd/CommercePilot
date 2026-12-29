"""Add hashed one-time account verification and password reset tokens.

Revision ID: 7b31c9e4a602
Revises: 4c8a2e91d6f0
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "7b31c9e4a602"
down_revision: Union[str, Sequence[str], None] = "4c8a2e91d6f0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "account_tokens" not in inspector.get_table_names():
        op.create_table(
            "account_tokens",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("purpose", sa.String(length=30), nullable=False),
            sa.Column("token_hash", sa.String(length=64), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("token_hash", name="uq_account_tokens_token_hash"),
        )
    indexes = {item["name"] for item in inspect(bind).get_indexes("account_tokens")}
    for name, column in (
        ("ix_account_tokens_user_id", "user_id"),
        ("ix_account_tokens_purpose", "purpose"),
        ("ix_account_tokens_token_hash", "token_hash"),
        ("ix_account_tokens_expires_at", "expires_at"),
    ):
        if name not in indexes:
            op.create_index(name, "account_tokens", [column])


def downgrade() -> None:
    bind = op.get_bind()
    if "account_tokens" not in inspect(bind).get_table_names():
        return
    indexes = {item["name"] for item in inspect(bind).get_indexes("account_tokens")}
    for name in (
        "ix_account_tokens_expires_at",
        "ix_account_tokens_token_hash",
        "ix_account_tokens_purpose",
        "ix_account_tokens_user_id",
    ):
        if name in indexes:
            op.drop_index(name, table_name="account_tokens")
    op.drop_table("account_tokens")
