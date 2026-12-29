"""Add encrypted marketplace token and OAuth state columns."""
from alembic import op
import sqlalchemy as sa

revision = "a91c7e5b2d40"
down_revision = "8d4f2a91c7b3"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "connected_stores" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("connected_stores")}
    additions = [
        ("access_token_encrypted", sa.Text(), True, None),
        ("refresh_token_encrypted", sa.Text(), True, None),
        ("token_expires_at", sa.DateTime(timezone=True), True, None),
        ("token_scopes", sa.Text(), False, ""),
        ("oauth_state_hash", sa.String(64), True, None),
        ("oauth_state_expires_at", sa.DateTime(timezone=True), True, None),
    ]
    for name, column_type, nullable, default in additions:
        if name not in existing:
            op.add_column(
                "connected_stores",
                sa.Column(name, column_type, nullable=nullable, server_default=default),
            )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "connected_stores" not in inspector.get_table_names():
        return
    existing = {column["name"] for column in inspector.get_columns("connected_stores")}
    for name in (
        "oauth_state_expires_at",
        "oauth_state_hash",
        "token_scopes",
        "token_expires_at",
        "refresh_token_encrypted",
        "access_token_encrypted",
    ):
        if name in existing:
            op.drop_column("connected_stores", name)
