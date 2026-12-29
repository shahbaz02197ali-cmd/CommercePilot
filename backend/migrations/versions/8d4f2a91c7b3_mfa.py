"""Add MFA configuration, recovery codes and short-lived login challenges."""
from alembic import op
import sqlalchemy as sa

revision = "8d4f2a91c7b3"
down_revision = "7b31c9e4a602"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())

    if "mfa_configs" not in tables:
        op.create_table(
            "mfa_configs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("secret_encrypted", sa.Text(), nullable=False),
            sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("failed_attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("user_id", name="uq_mfa_configs_user_id"),
        )
    inspector = sa.inspect(bind)
    if "ix_mfa_configs_user_id" not in {i["name"] for i in inspector.get_indexes("mfa_configs")}:
        op.create_index("ix_mfa_configs_user_id", "mfa_configs", ["user_id"], unique=True)
    if "ix_mfa_configs_enabled" not in {i["name"] for i in inspector.get_indexes("mfa_configs")}:
        op.create_index("ix_mfa_configs_enabled", "mfa_configs", ["enabled"])

    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "mfa_recovery_codes" not in tables:
        op.create_table(
            "mfa_recovery_codes",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("code_hash", sa.String(64), nullable=False),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    inspector = sa.inspect(bind)
    indexes = {i["name"] for i in inspector.get_indexes("mfa_recovery_codes")}
    if "ix_mfa_recovery_codes_user_id" not in indexes:
        op.create_index("ix_mfa_recovery_codes_user_id", "mfa_recovery_codes", ["user_id"])
    if "ix_mfa_recovery_codes_code_hash" not in indexes:
        op.create_index("ix_mfa_recovery_codes_code_hash", "mfa_recovery_codes", ["code_hash"], unique=True)

    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    if "mfa_challenges" not in tables:
        op.create_table(
            "mfa_challenges",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    inspector = sa.inspect(bind)
    indexes = {i["name"] for i in inspector.get_indexes("mfa_challenges")}
    if "ix_mfa_challenges_user_id" not in indexes:
        op.create_index("ix_mfa_challenges_user_id", "mfa_challenges", ["user_id"])
    if "ix_mfa_challenges_token_hash" not in indexes:
        op.create_index("ix_mfa_challenges_token_hash", "mfa_challenges", ["token_hash"], unique=True)
    if "ix_mfa_challenges_expires_at" not in indexes:
        op.create_index("ix_mfa_challenges_expires_at", "mfa_challenges", ["expires_at"])


def downgrade():
    op.drop_table("mfa_challenges")
    op.drop_table("mfa_recovery_codes")
    op.drop_table("mfa_configs")
