---
name: diagnosing-bugs
description: Use when a console action, API request or workspace visualization behaves unexpectedly.
---

# Diagnose a bug

Repeat the smallest failing action. For a workspace issue, use a throwaway
account with the same role. Record the expected and actual results, browser,
and whether the request went through Vite, local nginx or Docker. For a
failed request, keep its method, path and status. Remove tokens and cookies
from anything shared. [Issue guidelines](../../../CONTRIBUTING.md#issues)

| Symptom | What to check |
| --- | --- |
| Sign-in repeats on a console page | On load, `AuthContext` calls `/api/v1/auth/refresh`, then `/api/v1/auth/me` if refresh succeeds. Check which call failed in the browser's Network panel. [Auth provider](../../../frontend/src/context/AuthContext.jsx) |
| A workspace changes but its tab still shows old data | Compare the key passed to `cachedGet` with the prefix passed to `invalidate` after the change. The default cache lifetime is 30 seconds. [Request cache](../../../frontend/src/utils/requestCache.js) · [Dashboard](../../../frontend/src/pages/Dashboard.jsx) |
| The console loads but plots fail | Check the selected workspace, the `/vis/w/<slug>/` link and its response. `/api/v1/health` checks the database. `/api/v1/health/components` also reports Visdom reachability, the internal certificate and metering. [Request paths](../../context/architecture.md) · [Health checks](../../../gateway/app/routers/health.py) |

For a Docker issue, match the time of the failing request with the relevant
service's logs. For a code fix, cover the original action in the nearest page,
component or gateway test. [Operations guide](../../../deploy/MONITORING.md) · [Contributing](../../../CONTRIBUTING.md#pull-requests)
