# Copyright 2017-present, The Visdom Authors

"""Track workspace invite sends independently of invite state."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c8d4a9e2f671"
down_revision: Union[str, Sequence[str], None] = "df83b9c12a06"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "workspace_invite_sends",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_workspace_invite_sends_workspace_id",
        "workspace_invite_sends",
        ["workspace_id"],
    )
    op.create_index(
        "ix_workspace_invite_sends_sent_at",
        "workspace_invite_sends",
        ["sent_at"],
    )
    op.create_index(
        "ix_workspace_invite_sends_workspace_id_sent_at",
        "workspace_invite_sends",
        ["workspace_id", "sent_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_workspace_invite_sends_workspace_id_sent_at",
        table_name="workspace_invite_sends",
    )
    op.drop_index("ix_workspace_invite_sends_sent_at", table_name="workspace_invite_sends")
    op.drop_index("ix_workspace_invite_sends_workspace_id", table_name="workspace_invite_sends")
    op.drop_table("workspace_invite_sends")
