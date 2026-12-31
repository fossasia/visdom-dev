# Change impact map

Start with the entry point, then check the files that consume its output.

| Change | Entry point | Follow through to |
| --- | --- | --- |
| API response or access rule | [Routers](../../gateway/app/routers), [dependencies](../../gateway/app/dependencies.py) | Request/response schema used by the route, its [gateway test](../../gateway/tests), and the calling [page](../../frontend/src/pages) or [component](../../frontend/src/components) |
| Database column or default | [Models](../../gateway/app/models.py) | [Alembic revisions](../../gateway/alembic/versions), [migration and drift checks](testing.md), and any reads of pre-existing rows |
| Plan or quota | [Plan definitions](../../gateway/app/billing.py), [usage checks](../../gateway/app/usage.py) | Route that enforces the limit, existing plan rows, [billing tab](../../frontend/src/components/workspace/BillingTab.jsx) and [quota guide](../skills/plan-limits/SKILL.md) |
| Staff sign-in | [Login](../../frontend/src/pages/Login.jsx), [staff identity](../../gateway/app/admin/identity.py) | [Redirects](../../frontend/src/utils/helpers.js), [session handling](../../frontend/src/context/AuthContext.jsx), [staff links](../../gateway/app/admin/bootstrap.py), [login tests](../../frontend/src/pages/__tests__/Login.test.jsx) and [migration tests](../../gateway/tests/test_staff_login_migration.py) |
| Staff action | [Panel](../../gateway/app/admin/panel.py), [roles](../../gateway/app/admin/roles.py) | [Permission grants](../../gateway/app/admin/permissions.py), [audit wording](../../gateway/app/admin/wording.py), [templates](../../gateway/app/admin/templates/sqladmin) and [staff guide](../skills/staff-console-view/SKILL.md) |
| Workspace page or invitation | [Route tree](../../frontend/src/App.jsx), [dashboard](../../frontend/src/pages/Dashboard.jsx) | [Workspace components](../../frontend/src/components/workspace), [workspace router](../../gateway/app/routers/workspaces.py), affected component tests |
| Scheduled work | [Application lifespan](../../gateway/app/main.py) | Worker module, [settings](../../gateway/app/config.py), [Compose](../../docker-compose.yml), and the [background loop guide](../skills/background-loop/SKILL.md) |
| Proxy route or service setting | [Compose](../../docker-compose.yml), [nginx template](../../deploy/nginx.conf.template) | [Configuration guide](../skills/deploy-config/SKILL.md), relevant example settings and [setup instructions](../../README.md#getting-started) |
