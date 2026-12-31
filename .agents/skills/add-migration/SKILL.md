---
name: add-migration
description: Use when changing the gateway database schema, migrating stored data or fixing migration drift.
---

# Add a gateway migration

1. From `gateway/`, point `DATABASE_URL` at a disposable local PostgreSQL database and set a local `JWT_SECRET`. Run `alembic upgrade head`. Alembic reads the gateway settings and imports the models to populate `Base.metadata`. [Settings](../../../gateway/app/config.py) · [Alembic setup](../../../gateway/alembic/env.py)
2. For a schema change, update the [models](../../../gateway/app/models.py) and run `alembic revision --autogenerate -m "describe the change"`. For a data-only change, use `alembic revision -m "describe the change"` and write the data operations yourself.
3. Read each revision in both directions. The first new revision follows the current head on `main`. Each later revision sets `down_revision` to the preceding revision on the branch. Check renames, server defaults and existing rows. For example, fill nulls before making a column non-nullable. [Backfill example](../../../gateway/alembic/versions/c1e5b83a47d2_active_flag_defaults.py) · [Contribution guide](../../../CONTRIBUTING.md#database-migrations)
4. Reproduce the migration job on an empty disposable database. From `gateway/`, run the commands below in order. The drift check compares the migrated schema to the models. For a changed server default, inspect the explicit alteration and verify the resulting default in PostgreSQL. The drift check skips server-default comparisons. For a data migration, check representative existing rows. [CI workflow](../../../.github/workflows/ci.yml) · [Drift check](../../../gateway/scripts/check_migration_drift.py)

   ```sh
   alembic upgrade head
   python scripts/check_migration_drift.py
   TEST_POSTGRES_URL="$DATABASE_URL" pytest tests/test_plan_move_races.py \
     tests/test_staff_account_races.py \
     tests/test_password_reset.py::test_password_policy_after_waiting_for_staff_access \
     tests/test_staff_login_migration.py
   alembic downgrade base
   alembic upgrade head
   ```
