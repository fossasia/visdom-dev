---
name: background-loop
description: Use when adding or changing a periodic gateway job or its startup and shutdown behavior.
---

# Change a gateway background job

1. Put the work for one pass in the owning module. The gateway calls `usage_rollup.sample_once`, `retention.sweep_once`, `account_deletion.erase_once` and `invites.expire_once`. For new blocking jobs, open and close the database session inside the worker that uses it. [Usage sampler](../../../gateway/app/usage_rollup.py) · [Retention](../../../gateway/app/retention.py) · [Account deletion](../../../gateway/app/account_deletion.py) · [Invite expiry](../../../gateway/app/invites.py)
2. Check what happens if two gateway workers wake together. The sampler takes a PostgreSQL advisory lock for its transaction. Retention and account deletion use `only_sweep` with separate keys for the whole pass. Invite expiry uses conditional deletes that can run again. Use the pattern that fits the work. [Usage lock](../../../gateway/app/usage_rollup.py) · [Sweep lock](../../../gateway/app/retention.py)
3. Register the task in `lifespan` under its own setting. Usage waits `USAGE_SAMPLE_SECONDS` before every sample. The slower jobs first wait `FIRST_TICK_SECONDS`. Invite expiry uses `INVITE_EXPIRY_DAYS` for the age cutoff and `INVITE_SWEEP_HOURS` for the interval. [Settings](../../../gateway/app/config.py) · [Task schedules](../../../gateway/app/main.py)
4. Run blocking work with `asyncio.to_thread`. Log a failed pass and let the next tick run. The lifespan cancels and awaits each loop task on shutdown. A thread already running a pass can continue. The current usage loop can close its session while `sample_once` still uses it. When changing a loop, stop scheduling new passes and wait for the current worker to finish before shutdown returns. [Loop and shutdown code](../../../gateway/app/main.py)
5. Test cancellation while the loop is asleep and while a pass is running. For the latter, hold the worker at a known point and check that shutdown waits and the session stays open until the pass finishes. The invite tests also cover startup, the first delay and recovery after a failed pass. [Usage tests](../../../gateway/tests/test_usage_rollup.py) · [Loop tests](../../../gateway/tests/test_invite_expiry.py)
