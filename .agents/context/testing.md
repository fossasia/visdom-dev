# Testing

[AGENTS.md](../../AGENTS.md#ci-commands) lists the commands and working directories for all six [CI jobs](../../.github/workflows/ci.yml).

- Gateway tests live in [gateway/tests](../../gateway/tests). Its [fixtures](../../gateway/tests/conftest.py) use an in-memory SQLite database and build tables from SQLAlchemy metadata. Add coverage for the caller that succeeds and the caller whose request should be refused.
- For schema or staff login changes, run the [migration checks](../skills/add-migration/SKILL.md) on disposable PostgreSQL 16. Set `TEST_POSTGRES_URL` to that test database for the account concurrency and staff login migration tests. They skip without it. [The drift check](../../gateway/scripts/check_migration_drift.py) compares the migrated database with the models. The downgrade and second upgrade exercise both directions of the revision chain.
- React tests use Vitest and React Testing Library. Put cases next to the changed page, component or utility in its `__tests__/` directory. [Test setup](../../frontend/src/test/setup.js) is shared. The production build is a separate CI job.
- For visible changes, use a test account and include screenshots or a short screencast as described in [CONTRIBUTING.md](../../CONTRIBUTING.md#pull-requests).
