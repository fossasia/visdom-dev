---
name: plan-limits
description: Use when adding a plan limit or changing how the gateway measures, enforces or displays it.
---

# Change a plan limit

1. For a new limit, add the key to `LIMIT_KEYS` and to each tier in `DEFAULT_PLANS`. Use a nonnegative integer for a ceiling and `None` for unlimited. `validate_limits` requires every known key. A missing value in stored plan data reads as zero. [Plan definitions](../../../gateway/app/billing.py)
2. Backfill the key in each existing plan's `limits` JSON, including custom plans. Preserve other keys and values already set. The default seeder only inserts missing plans. Update feature text if the offer changes. [Storage limit migration](../../../gateway/alembic/versions/a8c4e17b3d92_plan_storage_limit.py)
3. Match the check to the operation. Workspace and key creation use `refuse_if_at_limit`, which locks the account, checks its allowance and raises HTTP 402 at the ceiling. Add new count-based resources to `COUNTERS` and `_REFUSALS`. Invites and join approvals use `refuse_if_no_seat` to include reservations. Accepting an invite uses `refuse_if_full` so its own reservation is counted only once. Storage uses the owner's latest byte readings. Both Visdom resolvers return `storage_full` so reads and deletions stay available. [Usage checks](../../../gateway/app/usage.py) · [Membership routes](../../../gateway/app/routers/workspaces.py) · [Visdom resolvers](../../../gateway/app/routers/visdom.py)
4. Add the public limit to `PlanLimits`. For an account usage meter, update `SubscriptionUsage`, `_build_subscription` and the Billing tab together. The existing storage meter reports bytes and the plan stores its ceiling in MB. [Schemas](../../../gateway/app/schemas/__init__.py) · [Billing response](../../../gateway/app/routers/billing.py) · [Billing tab](../../../frontend/src/components/workspace/BillingTab.jsx)
5. Test the last allowed operation, the first refusal, an unlimited plan and a bypass. Check that the meter agrees with enforcement. Create free-tier workspaces through the endpoint because the `make_workspace` fixture upgrades the owner to enterprise. [Billing tests](../../../gateway/tests/test_billing.py) · [Bypass tests](../../../gateway/tests/test_limit_bypass.py) · [Fixtures](../../../gateway/tests/conftest.py)
