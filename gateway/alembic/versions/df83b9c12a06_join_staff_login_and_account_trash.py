# Copyright 2017-present, The Visdom Authors
# SPDX-License-Identifier: Apache-2.0

"""Join staff login and account trash after both schemas have been applied."""

import secrets

import bcrypt
import sqlalchemy as sa
from alembic import op

revision = "df83b9c12a06"
down_revision = ("f5a892e41cb7", "a2946b7c802f")
branch_labels = None
depends_on = None


def upgrade():
    # Workers from before shared login still pass this column to bcrypt.
    unusable = bcrypt.hashpw(secrets.token_urlsafe(32).encode(), bcrypt.gensalt()).decode()
    op.execute(sa.text("UPDATE admin_users SET password_hash = :hash WHERE password_hash IS NULL").bindparams(hash=unusable))


def downgrade():
    pass
