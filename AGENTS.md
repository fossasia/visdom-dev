# Visdom Dev contributor guide

Visdom Dev hosts workspaces for [visdom](https://github.com/fossasia/visdom). The Python gateway handles accounts, workspace access, billing and usage. The React app serves workspace owners and members. Staff use the same dashboard sign-in to reach the SQLAdmin console at `/admin/`.

Start with the [setup guide](README.md) and [contribution rules](CONTRIBUTING.md). This file is the single source of project rules for coding agents.

## Find the code

| For | Start here |
| --- | --- |
| Request paths, Compose services and proxy routes | [Architecture](.agents/context/architecture.md) |
| FastAPI routers, SQLAlchemy models, Alembic and staff permissions | [Backend](.agents/context/backend.md) |
| React routes, session state, API calls and notifications | [Frontend](.agents/context/frontend.md) |
| Test locations and database setup | [Testing](.agents/context/testing.md) |
| A change that crosses directories | [Change impact map](.agents/context/change-impact-map.md) |
| A step-by-step guide for a task | [Skills](.agents/skills/README.md) |
| Colours, type, corners and shadows on any screen | [Design system](DESIGN.md) |

## CI commands

[CI](.github/workflows/ci.yml) uses Python 3.12 and Node 22. Each job runs the install command in its own working directory.

| Directory | Job | Install | Checks in order |
| --- | --- | --- | --- |
| `gateway/` | Lint | `pip install -r requirements.txt -c constraints.txt` | `ruff check .` |
| `gateway/` | Tests | same Python install | `pytest tests/ -v` |
| `gateway/` | Migrations | same Python install | `alembic upgrade head` → `python scripts/check_migration_drift.py` → [PostgreSQL tests](.agents/skills/add-migration/SKILL.md) → `alembic downgrade base` → `alembic upgrade head` |
| `frontend/` | Lint | `npm ci` | `npm run lint` |
| `frontend/` | Tests | `npm ci` | `npm test` |
| `frontend/` | Build | `npm ci` | `npm run build` |

The migration job drops the schema during the downgrade. Use an empty, disposable PostgreSQL 16 database and set `DATABASE_URL` and `JWT_SECRET` for that run.

## Submitting changes

- Branch from upstream `main`. Keep each pull request focused and sign off commits with `git commit -s`. Be able to explain every line.
- Cover new gateway behavior and frontend interactions. Update the schema and docs when an API changes. Pair model schema changes with an Alembic revision.
- Check staff access both when displaying an action and when handling it. Follow the [staff console guide](.agents/skills/staff-console-view/SKILL.md) when changing permissions or audit records.
- Keep secrets and personal data out of commits, logs shared for review and screenshots. Put sample settings in the relevant tracked example.
- Describe what changed and why. Include screenshots or a short screencast when the screen changes. Review the [submission guide](.agents/skills/check-before-pr/SKILL.md) before opening a pull request.
