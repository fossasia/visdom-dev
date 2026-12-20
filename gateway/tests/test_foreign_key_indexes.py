# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

import importlib.util
from pathlib import Path

from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect

from app.database import Base
from app.models import APIKey, APIKeyWorkspace, SharedLink, Workspace, WorkspaceInvite

EXPECTED_INDEXES = (
    (APIKeyWorkspace, "ix_api_key_workspaces_workspace_id", ["workspace_id"]),
    (APIKey, "ix_api_keys_user_id", ["user_id"]),
    (SharedLink, "ix_shared_links_workspace_id", ["workspace_id"]),
    (Workspace, "ix_workspaces_created_by", ["created_by"]),
    (WorkspaceInvite, "ix_workspace_invites_invited_by", ["invited_by"]),
)


def test_foreign_key_lookup_columns_are_indexed():
    for model, index_name, columns in EXPECTED_INDEXES:
        indexes = {
            index.name: [column.name for column in index.columns]
            for index in model.__table__.indexes
        }
        assert indexes[index_name] == columns


def test_foreign_key_index_migration_stays_one_line():
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    script = ScriptDirectory.from_config(config)
    assert len(script.get_heads()) == 1
    assert script.get_revision("5c022a35b48d").down_revision == "c8d4a9e2f671"


def test_foreign_key_index_migration_creates_and_drops_indexes(tmp_path):
    path = Path(__file__).resolve().parents[1] / "alembic/versions/5c022a35b48d_index_foreign_key_lookup_columns.py"
    spec = importlib.util.spec_from_file_location("fk_indexes", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    engine = create_engine(f"sqlite:///{tmp_path}/fk_indexes.db")
    Base.metadata.create_all(engine)
    try:
        with engine.begin() as connection:
            for _model, index_name, _ in EXPECTED_INDEXES:
                connection.exec_driver_sql(f"DROP INDEX IF EXISTS {index_name}")

            context = MigrationContext.configure(connection)
            with Operations.context(context):
                migration.upgrade()
                migration.upgrade()

            inspector = inspect(connection)
            for model, index_name, columns in EXPECTED_INDEXES:
                found = {
                    index["name"]: index["column_names"]
                    for index in inspector.get_indexes(model.__tablename__)
                }
                assert found[index_name] == columns

            with Operations.context(context):
                migration.downgrade()
                migration.downgrade()

            inspector = inspect(connection)
            for model, index_name, _ in EXPECTED_INDEXES:
                names = {index["name"] for index in inspector.get_indexes(model.__tablename__)}
                assert index_name not in names
    finally:
        engine.dispose()
