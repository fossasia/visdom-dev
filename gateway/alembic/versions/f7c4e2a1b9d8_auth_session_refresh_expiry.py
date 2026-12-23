"""track the latest refresh-token expiry per auth session"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op


revision: str = "f7c4e2a1b9d8"
down_revision: Union[str, Sequence[str], None] = "9a7d2e1c4b6f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("auth_sessions", sa.Column("refresh_expires_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("auth_sessions", "refresh_expires_at")
