# Gateway backend

## Routes

FastAPI mounts these routers under `/api/v1`. The same entry point starts the background jobs and mounts the staff console at `/admin` when `ADMIN_ENABLED` is set. The console requires `ADMIN_SECRET`. [Application entry point](../../gateway/app/main.py)

| Prefix | What it serves |
| --- | --- |
| [`/auth`](../../gateway/app/routers/auth.py) | Registration, sign-in, sessions, password resets and account deletion requests. |
| [`/workspaces`](../../gateway/app/routers/workspaces.py) | Workspaces, ownership, members, invites and shared links. |
| [`/keys`](../../gateway/app/routers/api_keys.py) | Creating, listing and revoking API keys. |
| [`/billing`](../../gateway/app/routers/billing.py) | Plan offers, subscriptions, checkout and the Stripe webhook. |
| [`/usage`](../../gateway/app/routers/usage.py) | Monthly active minutes and current storage for workspaces the account owns. |
| [`/visdom`](../../gateway/app/routers/visdom.py) | Resolving a workspace slug and an API key or session into a workspace ID, role and storage status. |
| [`/health`](../../gateway/app/routers/health.py) | Database connectivity and component health, including the usage sampler. |

## Data and access

- `Workspace.created_by` identifies the owner whose plan pays for the workspace. `Membership` records each user's role and status. `APIKeyWorkspace` binds a scoped key to its workspaces. [Models](../../gateway/app/models.py)
- Request handlers get a SQLAlchemy session through `get_db`. It closes the session after the request. The code that writes the change commits it. [Request dependencies](../../gateway/app/dependencies.py)
- PostgreSQL gets schema and data changes through Alembic. The gateway test fixture builds tables from model metadata in SQLite and seeds the plans. CI checks the migration chain separately. [Migration guide](../skills/add-migration/SKILL.md) · [Test fixture](../../gateway/tests/conftest.py)
- `Plan.limits` holds the limits for each tier. The billing module reads them. The usage module applies account and platform bypasses and counts what the account uses. [Plan catalog](../../gateway/app/billing.py) · [Usage checks](../../gateway/app/usage.py)
- Staff sign in with their dashboard credentials. An active `AdminUser` links to the dashboard user by ID. Use the [bootstrap command](../../gateway/app/admin/bootstrap.py) with the confirmed account ID and email to grant access. See [staff setup and upgrades](../../README.md#the-staff-console). Roles control model access and editable fields. Staff grants can also give an admin access to the audit trail. [Console](../../gateway/app/admin/panel.py) · [Roles](../../gateway/app/admin/roles.py) · [Grants](../../gateway/app/admin/permissions.py)
