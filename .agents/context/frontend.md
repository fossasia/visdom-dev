# Frontend

Vite builds the React console. React Router maps URLs to components in
`frontend/src/pages/`. [Routes](../../frontend/src/App.jsx) · [Pages](../../frontend/src/pages/)

| URL | What the visitor sees |
| --- | --- |
| `/` | A signed-in user sees `Dashboard`. A signed-out visitor sees `Start` on the bare URL. A query string sends that visitor to sign in. [Route guard](../../frontend/src/components/ProtectedRoute.jsx) |
| `/login` | Dashboard and staff sign-in. A requested destination takes priority. Otherwise staff land at `/admin/` and other users at `/`. [Sign-in](../../frontend/src/pages/Login.jsx) · [Destination checks](../../frontend/src/utils/helpers.js) |
| `/register`, `/forgot-password`, `/reset-password` | Registration and password recovery forms. |
| `/share/:linkId` | After sign-in, `JoinWorkspace` asks for confirmation before requesting membership. [Join flow](../../frontend/src/pages/JoinWorkspace.jsx) |
| `/privacy`, `/cookies` | Both use `LegalPage` with different text. [Legal content](../../frontend/src/content/legal.js) |
| Other client URLs | `NotFound` links back to the console. |

`Dashboard` owns the selected workspace and tab. Workspaces, Members and
Shared Links need a selected workspace. Keys & API, Usage and Billing also
work without one. The Visualizations link opens `/vis/w/<slug>/`.
[Dashboard](../../frontend/src/pages/Dashboard.jsx) · [Tab components](../../frontend/src/components/workspace/)

`AuthContext` exports the shared Axios client, `api`. A page calls
`api.get('/workspaces')` to reach `/api/v1/workspaces`. The provider keeps the
access token in memory and attempts one refresh after a 401. [AuthContext](../../frontend/src/context/AuthContext.jsx)

`main.jsx` mounts a single toast container. Get `toast` from `useToast()` and
call `toast.success`, `toast.error`, `toast.info` or `toast.warning` in the
handler. Use `useConfirm()` when an action needs a decision or typed input.
[App entry point](../../frontend/src/main.jsx) · [Toast API](../../frontend/src/components/toast/useToast.js) · [Confirm dialog](../../frontend/src/context/ConfirmContext.jsx)
