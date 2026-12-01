---
name: frontend-page
description: Use when adding or changing a React console page, dashboard tab or user flow.
---

# Change a console page

1. For a new URL, put the component in `frontend/src/pages/` and register it in
   `App.jsx`. Wrap a signed-in route in `ProtectedRoute` so sign-in can return
   the user to the requested path and query. For a dashboard tab, add the tab
   in `Dashboard.jsx` and put its content with the other workspace components.
   Include its ID in `WORKSPACE_SCOPED_TABS` if it needs a selected workspace.
   [Routes](../../../frontend/src/App.jsx) · [Route guard](../../../frontend/src/components/ProtectedRoute.jsx) · [Dashboard](../../../frontend/src/pages/Dashboard.jsx)
2. Use `usePageTitle` for the browser title. Get the current user from
   `useAuth()` and call the shared `api` with paths relative to `/api/v1`.
   For example, the create-workspace form posts to `/workspaces`, shows the
   gateway error in the form and sends a success toast after the request succeeds.
   [Page title](../../../frontend/src/hooks/usePageTitle.js) · [API client](../../../frontend/src/context/AuthContext.jsx) · [Create workspace form](../../../frontend/src/components/workspace/CreateWorkspaceModal.jsx)
3. For actions that need confirmation, handle cancellation before sending the
   request. The join page uses `useConfirm()` for consent and `useToast()` for the
   result. Its tests cover both choices. Put new tests in a `__tests__/` folder
   next to the component you change. Include a screenshot or screencast in the
   PR for a visible change.
   [Join page](../../../frontend/src/pages/JoinWorkspace.jsx) · [Page tests](../../../frontend/src/pages/__tests__/JoinWorkspace.test.jsx) · [Contributing](../../../CONTRIBUTING.md)
