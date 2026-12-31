---
name: deploy-config
description: Use when changing a service setting, a Docker port or an nginx route for the hosted stack or local development.
---

# Change deployment settings

| What changes | Files to update |
| --- | --- |
| A gateway setting | Define it in `Settings`. If local gateway users set it, document it in the gateway example. To expose it in Docker, pass it under `gateway.environment` and update the Docker example. [Settings](../../../gateway/app/config.py) · [Gateway example](../../../gateway/.env.example) · [Compose](../../../docker-compose.yml) · [Docker example](../../../.env.docker.example) |
| A Vite proxy target | The development server reads `VITE_API_URL` for `/api` and `VITE_VISDOM_URL` for `/vis`. Keep the frontend example in step. [Vite config](../../../frontend/vite.config.js) · [Frontend example](../../../frontend/.env.example) |
| An nginx route | Update the Docker template and the local config when both serve the route. Docker nginx serves the built console and hashes workspace requests across instances. Local nginx forwards the console to Vite and has one Visdom upstream. [Docker template](../../../deploy/nginx.conf.template) · [Local config](../../../nginx/visdom-dev.conf) |

Follow the value through to its consumer. For instance, Compose passes
`GATEWAY_PORT` to the gateway as `PORT` and to the proxy as `GATEWAY_PORT`.
Visdom's internal port is for signed gateway calls, so it stays on the
container network. [Services](../../../docker-compose.yml) · [Internal port](../../../deploy/INTERNAL.md)

From the root of a configured checkout, run `docker compose config --quiet`
to validate the Compose file without printing its settings. In a running
stack, `docker compose exec proxy nginx -t` checks the rendered nginx config.
For the hand-run proxy, use the config check in the [local setup](../../../nginx/README.md).
