---
name: api-endpoint
description: Use when adding or changing a FastAPI endpoint in the gateway.
---

# Change a gateway endpoint

1. Find the owning router and define paths relative to its prefix. Register a new router in `app.main` under `/api/v1`. Reuse the neighboring Pydantic request and response models. The workspace router keeps its contracts in `schemas/workspace.py`. [Router registration](../../../gateway/app/main.py) · [Workspace schemas](../../../gateway/app/schemas/workspace.py)
2. Match access to the caller. Signed-in routes use `get_current_user`. For member-only workspace actions, `_require_member` returns 404 to callers without active membership. `_require_admin` also checks the workspace role. For API keys, use `get_api_key` and check `enforce_api_key_workspace_scope` once the target workspace is known. [Dependencies](../../../gateway/app/dependencies.py) · [Workspace routes](../../../gateway/app/routers/workspaces.py) · [Key resolution](../../../gateway/app/routers/visdom.py)
3. Use `Depends(get_db)` for the request session. Commit related writes together. Where a uniqueness check can race another request, `commit_or_conflict` rolls back an integrity error and returns the caller's chosen HTTP error. Handle an earlier failing flush at the point where it occurs, as `create_workspace` does. [Commit helper](../../../gateway/app/dependencies.py) · [Workspace creation](../../../gateway/app/routers/workspaces.py)
4. Update affected callers and API docs when the path or payload changes. The React console's `api` client already prefixes requests with `/api/v1`. Exercise the HTTP route through the `client` fixture and cover success, access checks and relevant input or conflict errors. [Console client](../../../frontend/src/context/AuthContext.jsx) · [Gateway fixtures](../../../gateway/tests/conftest.py) · [Workspace tests](../../../gateway/tests/test_workspaces.py)
