# Copyright 2017-present, The Visdom Authors

"""Index foreign key lookup columns on existing core tables.

Revision ID: 5c022a35b48d
Revises: c8d4a9e2f671
Create Date: 2026-12-20

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "5c022a35b48d"
down_revision: Union[str, Sequence[str], None] = "c8d4a9e2f671"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEXES = (
    ("ix_api_key_workspaces_workspace_id", "api_key_workspaces", ["workspace_id"]),
    ("ix_api_keys_user_id", "api_keys", ["user_id"]),
    ("ix_shared_links_workspace_id", "shared_links", ["workspace_id"]),
    ("ix_workspaces_created_by", "workspaces", ["created_by"]),
    ("ix_workspace_invites_invited_by", "workspace_invites", ["invited_by"]),
)

_TABLE_SCHEMA_SQL = sa.text(
    """
    SELECT n.nspname
    FROM pg_class c
    JOIN pg_namespace n ON n.oid = c.relnamespace
    WHERE c.oid = to_regclass(:table)
    """
)

_INDEX_STATE_SQL = sa.text(
    """
    SELECT
        n.nspname,
        t.relname,
        i.indisvalid,
        i.indisready,
        i.indisunique,
        i.indpred IS NOT NULL AS is_partial,
        am.amname AS access_method,
        ARRAY(
            SELECT COALESCE(a.attname::text, '<expression>')
            FROM unnest(i.indkey) WITH ORDINALITY AS k(attnum, ord)
            LEFT JOIN pg_attribute a
              ON a.attrelid = t.oid
             AND a.attnum = k.attnum
            WHERE k.ord <= i.indnkeyatts
            ORDER BY k.ord
        ) AS column_names
    FROM pg_class c
    JOIN pg_index i ON i.indexrelid = c.oid
    JOIN pg_class t ON t.oid = i.indrelid
    JOIN pg_namespace n ON n.oid = c.relnamespace
    JOIN pg_am am ON am.oid = c.relam
    WHERE c.relname = :name
      AND n.oid = (SELECT relnamespace FROM pg_class WHERE oid = to_regclass(:table))
    """
)


def _table_schema(bind, table: str):
    return bind.execute(_TABLE_SCHEMA_SQL, {"table": table}).scalar_one_or_none()


def _index_state(bind, name: str, table: str):
    return bind.execute(_INDEX_STATE_SQL, {"name": name, "table": table}).one_or_none()


def upgrade() -> None:
    """Upgrade schema."""
    bind = op.get_bind()
    context = op.get_context()
    if bind.dialect.name == "postgresql":
        # Avoid blocking writes while indexing existing tables in production.
        with context.autocommit_block():
            for name, table, columns in INDEXES:
                if not context.as_sql:
                    state = _index_state(bind, name, table)
                    if state is not None:
                        (
                            existing_schema,
                            existing_table,
                            is_valid,
                            is_ready,
                            is_unique,
                            is_partial,
                            access_method,
                            existing_columns,
                        ) = state
                        if existing_table != table:
                            raise RuntimeError(
                                f"Index {name} already exists on {existing_table}, expected {table}"
                            )
                        if is_valid and is_ready:
                            if is_unique or access_method != "btree":
                                raise RuntimeError(
                                    f"Index {name} on {table} must be a non-unique btree index"
                                )
                            if is_partial:
                                raise RuntimeError(
                                    f"Index {name} on {table} is partial, expected full index on {columns}"
                                )
                            if list(existing_columns) != columns:
                                raise RuntimeError(
                                    f"Index {name} on {table} indexes {list(existing_columns)}, expected {columns}"
                                )
                            continue
                        op.drop_index(
                            name,
                            table_name=table,
                            schema=existing_schema,
                            if_exists=True,
                            postgresql_concurrently=True,
                        )
                op.create_index(name, table, columns, postgresql_concurrently=True)
    else:
        for name, table, columns in INDEXES:
            op.create_index(name, table, columns, if_not_exists=True)


def downgrade() -> None:
    """Downgrade schema."""
    bind = op.get_bind()
    context = op.get_context()
    if bind.dialect.name == "postgresql":
        with context.autocommit_block():
            for name, table, _ in reversed(INDEXES):
                drop_kwargs = {
                    "table_name": table,
                    "if_exists": True,
                    "postgresql_concurrently": True,
                }
                if not context.as_sql:
                    schema = _table_schema(bind, table)
                    if schema is None:
                        continue
                    drop_kwargs["schema"] = schema
                op.drop_index(name, **drop_kwargs)
    else:
        for name, table, _ in reversed(INDEXES):
            op.drop_index(name, table_name=table, if_exists=True)
