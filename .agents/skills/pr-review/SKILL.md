---
name: pr-review
description: Use when reviewing a contributor's pull request before merge.
---

# Review a pull request

1. Read the description and diff against its base. Trace one real request or user action through each changed layer using the [change impact map](../../context/change-impact-map.md).
2. Check the behavior for existing records, a refused request and a repeated action where relevant. For a schema change, inspect both directions of the Alembic revision. For a staff action, check the permission on the handler and the resulting audit entry.
3. Compare coverage and CI results with [AGENTS.md](../../../AGENTS.md#ci-commands). Inspect screenshots for visible changes. Check that public API changes agree with their schemas and documentation.
4. Report the file, the condition that produces the problem, its effect and a way to verify the fix. Distinguish a demonstrated defect from a question for the author.
