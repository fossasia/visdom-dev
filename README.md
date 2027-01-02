# Visdom Dev

Visdom Dev is the multi-tenant control plane for [Visdom](https://github.com/fossasia/visdom), the FOSSASIA visualization tool for live, rich experiment data. It adds the pieces a hosted, team-based Visdom deployment needs but the open-source visdom server doesn't provide on its own: user accounts, workspaces, role-based team access, shareable invite links, scoped API keys, plans and billing, all sitting in front of the existing visdom UI.

| Directory | What it is |
|---|---|
| `gateway/` | FastAPI backend. Accounts, workspaces, memberships, shared links, API keys, plans and limits, usage metering, retention, account deletion, and the staff console at `/admin/`. It also answers visdom's "who is this and which workspace" question. |
| `frontend/` | React + Vite console where people manage their account, workspaces and team. See [frontend/README.md](frontend/README.md). |
| `nginx/` | A reverse proxy config for running the pieces by hand on one machine. See [nginx/README.md](nginx/README.md). |
| `deploy/` | Everything the Docker stack needs beyond the compose file: the proxy image, its nginx template, the internal certificate script, backups, build cleanup and monitoring. |
| `bench/` | Load and capacity measurements. See [bench/README.md](bench/README.md). |

The visdom server itself lives in [fossasia/visdom](https://github.com/fossasia/visdom). Its `dev` branch has the workspace support this project relies on.

## Status

A test deployment runs at **[visdom.dev](https://visdom.dev)**, with the visdom server behind the same origin at `/vis/`. [TESTER_QUICKSTART.md](TESTER_QUICKSTART.md) walks through registering, making a workspace, and writing plots to it.

The project is under active development.

## Features

- Email/password accounts with short-lived JWT access tokens and rotating HTTP-only refresh cookies
- Password reset by emailed single-use link, password change, and a profile with plan, join date and last sign-in. Passwords can be at most 72 bytes (bcrypt's limit), so accented and non-Latin characters count for more than one
- Workspaces with admin/member/viewer roles
- Two ways to add collaborators: direct email invites (the invitee must accept) and shareable join links (an admin must approve), both requiring explicit consent on both sides
- Invites work even for people who don't have an account yet: they're picked up automatically at registration
- API keys scoped to either an entire account or a hand-picked set of workspaces, with optional expiry
- Plans (Free, Pro, Enterprise) stored in the database, with limits on workspaces, members, API keys, storage and how long plot data is kept, enforced by the gateway
- Paid plans through Stripe, switched on by setting the Stripe keys; see [deploy/BILLING.md](deploy/BILLING.md)
- A Usage tab with active time and storage per workspace, from an hourly rollup of what the visdom instances report
- Old environments removed once they pass the plan's retention window, with a warning first (off until `RETENTION_ENFORCE` is set)
- People can delete their own account, with a 30 day waiting period that signing in cancels
- A staff console at `/admin/` with dashboard sign-in and staff roles: look up accounts and workspaces, suspend a workspace, manage memberships and staff, and read the audit trail
- The dashboard and staff console share a sidebar setting in your browser. Both start pinned open. Use the top-left button to show only icons, then hover or tab into the sidebar to see labels without moving the page. Press Escape to dismiss the preview.
- Privacy and cookie policy pages
- A "Visualizations" link from the console into the visdom server, and a link back, with both on one origin and sharing the sign-in session



## Getting started

### Prerequisites

- Python 3.12 and Node.js 22, the versions in `.python-version` and `.nvmrc`
- A running PostgreSQL instance (for local development against SQLite, see Testing below)

### Backend (gateway)

```bash
cd gateway
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -c constraints.txt

cp .env.example .env
# edit .env: set DATABASE_URL to your local Postgres instance and a real JWT_SECRET

python run.py
```

The gateway starts on `http://localhost:8085` by default (configurable via `PORT` in `.env`). Apply the schema first with `alembic upgrade head`, and again after pulling changes that add a migration. The Docker image runs this on container start, so only local runs need it by hand.

### Frontend

```bash
cd frontend
npm install

cp .env.example .env
# edit .env if your gateway isn't running on the default port

npm run dev
```

The console starts on `http://localhost:5173` and proxies `/api` to the gateway and `/vis` to a visdom server on `http://localhost:8097`.

To run the console, gateway and visdom together on one origin by hand, see [nginx/README.md](nginx/README.md).

### The whole stack with Docker

`docker-compose.yml` runs Postgres, the gateway, three visdom instances and an nginx proxy that serves the built console. The visdom image is built from a checkout of [fossasia/visdom](https://github.com/fossasia/visdom) on its `dev` branch, by default one directory up (`VISDOM_CONTEXT=../visdom`).

```bash
git clone -b dev https://github.com/fossasia/visdom.git ../visdom
cp .env.docker.example .env
# In .env, set the Postgres password, JWT_SECRET and both VISDOM_INTERNAL_*_KEY values.
# For a public deployment, also set FRONTEND_URL to the public HTTPS origin.
deploy/internal-cert.sh new
docker compose up -d --build
```

Then open `http://localhost:8080`. Migrations run when the gateway starts.

The proxy speaks plain HTTP. On a public server put something that terminates HTTPS in front of it (the test deployment uses Caddy) and set `COOKIE_SECURE=True`. Set `FRONTEND_URL` to the address people use to open the console, for example `https://visdom.example.org`, without a trailing slash. The gateway uses it to build email links. Keep `http://localhost:8080` only for local testing.

The proxy port is published on `127.0.0.1` only, so that HTTPS server has to run on the same host. Set `PUBLIC_HOST=0.0.0.0` in `.env` to publish it on every interface instead. Docker Engine older than 28 still lets other machines on the same local network reach a port published on localhost, so use Docker 28 or newer, or block `PUBLIC_PORT` in the host firewall.

More on running it:

| Doc | About |
|---|---|
| [deploy/INTERNAL.md](deploy/INTERNAL.md) | the port the gateway uses to talk to each visdom instance, its keys and certificate |
| [deploy/BILLING.md](deploy/BILLING.md) | setting up Stripe for paid plans |
| [deploy/BACKUPS.md](deploy/BACKUPS.md) | nightly backups to S3, and restoring |
| [deploy/CLEANUP.md](deploy/CLEANUP.md) | the weekly Docker build cleanup |
| [deploy/MONITORING.md](deploy/MONITORING.md) | health checks and what to do when one fails |

Set `SMTP_HOST`, `SMTP_PORT`, `MAIL_FROM` and any required relay credentials in `.env` to enable password resets, invitation emails and notifications. Keep credentials out of Git. Without a relay, invitees can still accept invitations in the dashboard and the recovery page explains that reset emails are unavailable. Set `SUPPORT_CONTACT` to an email address or HTTPS URL to show a support link on the recovery and billing pages. Leave it empty to hide the link. See `.env.docker.example` for retention settings.

The **Forgot password?** link on the shared sign-in page opens `/forgot-password`. The form shows the same confirmation for known and unknown addresses. For an active account, the gateway can issue up to three reset links in any rolling hour. Further requests show the same confirmation but send no email until the oldest of those three links is an hour old.

Each link opens `/reset-password` on `FRONTEND_URL`, works once and expires after one hour. A successful reset ends existing sessions and invalidates outstanding links. The user then signs in with the new password.

### The staff console

The staff console at `/admin/` uses the dashboard sign-in when `ADMIN_ENABLED=True` and `ADMIN_SECRET` is set. Staff go to the page they requested or, by default, to the console. **Switch to user mode** and **Switch to admin dashboard** let them move between the two. Each staff sign-in is recorded in the audit trail. The console renews its session while open and before a save. If renewal fails, the form stays open for another attempt. Signing out of either place ends the shared session. Staff use dashboard password recovery when email is configured. Changing or resetting an active staff member’s password requires at least 12 characters, including while the console is disabled.

**Users** and **Account trash** can filter by plan, join date and last sign-in. Choose **No plan** for accounts without an assigned plan or **Never signed in** for accounts with no sign-in history. Choose a column heading to sort, then choose it again to reverse the order. Dates use UTC calendar days. Hover over a recent date for the exact time.

In **Account trash**, click a row to select it or Shift-click to select a range. **Select all shown** applies to the current page. **Select deletable** replaces the selection with the accounts on that page that can be deleted. Review the accounts and affected workspaces before confirming. Permanent deletion requires a separate permission and only applies to accounts already in the trash.

If the list of affected workspaces changes after you open the page, that account stays in the trash for you to review again. Other eligible accounts in the same selection can still be deleted. If your session cannot be confirmed, the dialog keeps your selection and shows how to retry.

For a new installation, have the first superadmin register a dashboard account and send its **Account ID** from their profile through a trusted channel. Confirm their identity and email before granting access. In the gateway container, run:

```sh
docker compose exec gateway python -m app.admin.bootstrap you@example.org CONFIRMED_USER_ID superadmin
```

Replace `CONFIRMED_USER_ID` with the actual ID. A superadmin can add other staff in the console with their confirmed ID, email, and role.

**Upgrading an existing console.** Before upgrading, confirm the dashboard account IDs of existing staff, starting with an active superadmin. On the previous version, the signed-in dashboard account ID is available from the profile API at `GET /api/v1/auth/me`. Staff who only have a console account need to register a dashboard account first. Schedule a short staff-console maintenance window. Apply the gateway migration and use the new gateway to link each existing record:

```sh
docker compose exec gateway python -m app.admin.bootstrap you@example.org CONFIRMED_USER_ID
```

Omitting the role preserves the staff record, grants, audit history, and active status. Confirm the first superadmin can open a bookmarked admin page through the shared login before reopening the console. The migration keeps the old staff password column while older gateway workers drain. On rollback, staff who had a console password before the upgrade can use that password again. For each active staff member created under shared login, run the previous gateway's `python -m app.admin.bootstrap EMAIL ROLE` and set a console password. Use their existing role. The dashboard password is separate on that version.

## Testing

The gateway's test suite runs against an in-memory SQLite database, so no Postgres instance or `.env` file is required to run it:

```bash
cd gateway
pip install -r requirements.txt -c constraints.txt
pytest tests/ -v
```

The frontend includes an automated test suite using Vitest and React Testing Library.

To run the frontend tests:

```bash
cd frontend
npm install
npm test
```

Use `npm run build` to check that the frontend builds successfully.

## Benchmarks

`bench/` measures how much load a single visdom instance can take, against a real deployment rather than a mock. How to run each scenario, the results so far, and what they mean for scaling are all in [bench/README.md](bench/README.md). The headline: one visdom process saturates one core at ~575 line writes/s while three of four cores sit idle, and viewer fan-out is cheap enough that sharding by workspace is the right way past it.

## Linting

```bash
# Backend
cd gateway
ruff check .

# Frontend
cd frontend
npm run lint
```

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines on issues, pull requests, and running tests/linters before you submit one.

## License

This project is part of the FOSSASIA Visdom ecosystem. Licensing will be finalized to match the upstream [visdom](https://github.com/fossasia/visdom) project.
