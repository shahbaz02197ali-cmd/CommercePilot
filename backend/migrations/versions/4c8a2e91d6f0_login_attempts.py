"""Add persistent login throttling records.

Revision ID: 4c8a2e91d6f0
Revises: db20f59b1d36
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "4c8a2e91d6f0"
down_revision: Union[str, Sequence[str], None] = "db20f59b1d36"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    if "login_attempts" not in inspector.get_table_names():
        op.create_table(
            "login_attempts",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("email", sa.String(length=255), nullable=False),
            sa.Column("ip_address", sa.String(length=64), nullable=False),
            sa.Column("succeeded", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        )
    indexes = {item["name"] for item in inspect(bind).get_indexes("login_attempts")}
    for name, column in (
        ("ix_login_attempts_email", "email"),
        ("ix_login_attempts_ip_address", "ip_address"),
        ("ix_login_attempts_succeeded", "succeeded"),
        ("ix_login_attempts_attempted_at", "attempted_at"),
    ):
        if name not in indexes:
            op.create_index(name, "login_attempts", [column])


def downgrade() -> None:
    bind = op.get_bind()
    indexes = {item["name"] for item in inspect(bind).get_indexes("login_attempts")}
    for name in (
        "ix_login_attempts_attempted_at",
        "ix_login_attempts_succeeded",
        "ix_login_attempts_ip_address",
        "ix_login_attempts_email",
    ):
        if name in indexes:
            op.drop_index(name, table_name="login_attempts")
    if "login_attempts" in inspect(bind).get_table_names():
        op.drop_table("login_attempts")
