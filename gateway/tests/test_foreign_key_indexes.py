# Copyright 2017-present, The Visdom Authors
# All rights reserved.
#
# This source code is licensed under the license found in the
# LICENSE file in the root directory of this source tree.

import importlib.util
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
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


def _load_migration():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/5c022a35b48d_index_foreign_key_lookup_columns.py"
    spec = importlib.util.spec_from_file_location("fk_indexes", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def _patch_postgres_op(monkeypatch, migration, states):
    calls = []
    bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    context = SimpleNamespace(as_sql=False, autocommit_block=lambda: _track_autocommit(calls))

    monkeypatch.setattr(migration.op, "get_bind", lambda: bind)
    monkeypatch.setattr(migration.op, "get_context", lambda: context)
    monkeypatch.setattr(
        migration,
        "_index_state",
        lambda _bind, name, table: states.get((name, table)),
    )
    monkeypatch.setattr(
        migration.op,
        "create_index",
        lambda name, table, columns, **kwargs: calls.append(("create", name, table, columns, kwargs)),
    )
    monkeypatch.setattr(
        migration.op,
        "drop_index",
        lambda name, **kwargs: calls.append(("drop", name, kwargs)),
    )
    return calls


def _track_autocommit(calls):
    calls.append(("autocommit",))
    return nullcontext()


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
    migration = _load_migration()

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


def test_postgres_upgrade_skips_valid_and_rebuilds_invalid_indexes(monkeypatch):
    migration = _load_migration()
    states = {
        ("ix_api_key_workspaces_workspace_id", "api_key_workspaces"): (
            "api_key_workspaces",
            True,
            True,
            False,
            ["workspace_id"],
        ),
        ("ix_api_keys_user_id", "api_keys"): ("api_keys", False, True, False, ["user_id"]),
        ("ix_shared_links_workspace_id", "shared_links"): ("shared_links", True, False, False, ["workspace_id"]),
    }
    calls = _patch_postgres_op(monkeypatch, migration, states)

    migration.upgrade()

    assert calls == [
        ("autocommit",),
        ("drop", "ix_api_keys_user_id", {"table_name": "api_keys", "if_exists": True, "postgresql_concurrently": True}),
        ("create", "ix_api_keys_user_id", "api_keys", ["user_id"], {"postgresql_concurrently": True}),
        (
            "drop",
            "ix_shared_links_workspace_id",
            {"table_name": "shared_links", "if_exists": True, "postgresql_concurrently": True},
        ),
        ("create", "ix_shared_links_workspace_id", "shared_links", ["workspace_id"], {"postgresql_concurrently": True}),
        ("create", "ix_workspaces_created_by", "workspaces", ["created_by"], {"postgresql_concurrently": True}),
        (
            "create",
            "ix_workspace_invites_invited_by",
            "workspace_invites",
            ["invited_by"],
            {"postgresql_concurrently": True},
        ),
    ]


def test_postgres_upgrade_raises_on_wrong_table_collision(monkeypatch):
    migration = _load_migration()
    states = {("ix_shared_links_workspace_id", "shared_links"): ("users", True, True, False, ["id"])}
    calls = _patch_postgres_op(monkeypatch, migration, states)

    with pytest.raises(RuntimeError, match="already exists on users, expected shared_links"):
        migration.upgrade()

    assert not any(call[1] == "ix_shared_links_workspace_id" for call in calls if len(call) > 1)


@pytest.mark.parametrize(
    ("is_partial", "existing_columns", "expected_error"),
    [
        (False, ["slug"], r"indexes \['slug'\], expected \['created_by'\]"),
        (False, [], r"indexes \[\], expected \['created_by'\]"),
        (True, ["created_by"], r"is partial, expected full index on \['created_by'\]"),
    ],
    ids=["wrong-columns", "expression-index", "partial-index"],
)
def test_postgres_upgrade_raises_on_definition_mismatch(
    monkeypatch, is_partial, existing_columns, expected_error
):
    migration = _load_migration()
    states = {
        ("ix_workspaces_created_by", "workspaces"): (
            "workspaces",
            True,
            True,
            is_partial,
            existing_columns,
        )
    }
    calls = _patch_postgres_op(monkeypatch, migration, states)

    with pytest.raises(RuntimeError, match=expected_error):
        migration.upgrade()

    assert not any(call[1] == "ix_workspaces_created_by" for call in calls if len(call) > 1)


def test_postgres_downgrade_drops_indexes_concurrently_in_reverse(monkeypatch):
    migration = _load_migration()
    calls = _patch_postgres_op(monkeypatch, migration, {})

    migration.downgrade()

    assert calls == [
        ("autocommit",),
        *[
            ("drop", name, {"table_name": table, "if_exists": True, "postgresql_concurrently": True})
            for name, table, _ in reversed(migration.INDEXES)
        ],
    ]
