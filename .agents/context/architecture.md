# Architecture

The browser uses one origin for the account console, the gateway and Visdom.
The Compose stack runs PostgreSQL, a FastAPI gateway, an nginx proxy and three
Visdom instances. PostgreSQL holds accounts and workspace membership. Compose
builds Visdom from a separate `fossasia/visdom` checkout and gives the instances
a shared volume for plot data. [Setup](../../README.md#the-whole-stack-with-docker) · [Compose services](../../docker-compose.yml) · [Database models](../../gateway/app/models.py)

| Request through Docker nginx | Where it goes |
| --- | --- |
| `/` and console page URLs | nginx serves the React build. A direct visit to a client route falls back to `index.html`, then React Router picks the page. [Proxy image](../../deploy/proxy.Dockerfile) · [Console routes](../../frontend/src/App.jsx) |
| `/api/v1/` | nginx forwards the request to FastAPI, which mounts routers for accounts, keys, workspaces, billing, usage, health and Visdom. [Gateway entry point](../../gateway/app/main.py) |
| `/admin/` | The gateway serves SQLAdmin. Staff sign in at `/login` with a dashboard account linked to an active staff record. Enabling it requires `ADMIN_ENABLED` and `ADMIN_SECRET`. [Gateway entry point](../../gateway/app/main.py) · [Staff console](../../gateway/app/admin/panel.py) |
| `/vis/w/<slug>/...` | nginx checks the session cookie or API key through `/api/v1/auth/verify`. It picks a Visdom instance by workspace slug, rewrites the path to `/vis/...` and passes the slug in `X-Visdom-Workspace`. Clients using `/vis/` can supply the workspace header directly. [Docker proxy](../../deploy/nginx.conf.template) · [Session verification](../../gateway/app/routers/auth.py) |

Visdom asks the gateway for the workspace ID and role. It calls
`/api/v1/visdom/resolve` for an API key and `/api/v1/visdom/resolve-session`
for a browser session. Both check active membership. The gateway also reads
usage from each instance over a separate, signed TLS connection.
[Workspace lookups](../../gateway/app/routers/visdom.py) · [Internal port](../../deploy/INTERNAL.md)

For a hand-run setup, local nginx sends console traffic to Vite and plot
traffic to one Visdom process. [Local proxy setup](../../nginx/README.md)
