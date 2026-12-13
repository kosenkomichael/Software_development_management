"""Link users to Telegram accounts."""

import sqlalchemy as sa
from alembic import op

revision = "d8a4f01b632e"
down_revision = "c7f2a5b9d126"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("telegram_user_id", sa.BigInteger(), nullable=True))
    op.create_unique_constraint("uq_users_telegram_user_id", "users", ["telegram_user_id"])


def downgrade() -> None:
    op.drop_constraint("uq_users_telegram_user_id", "users", type_="unique")
    op.drop_column("users", "telegram_user_id")
