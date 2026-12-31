---
name: check-before-pr
description: Use when preparing a commit or pull request for this repository.
---

# Prepare a pull request

1. Read the diff against upstream `main`, including new files. Keep the change focused. Check that examples, logs and screenshots contain only throwaway data.
2. Run the [CI checks](../../../AGENTS.md#ci-commands) that cover the change. For a model change, follow [add-migration](../add-migration/SKILL.md). For an API change, check the schema, caller and documentation together.
3. For a visible change, capture the affected screen with the same data before and after. Attach the images or a short screencast to the description. If a maintainer adds `needs-screencast`, include a video that meets the [screencast workflow](../../../.github/workflows/screencast-required.yml) requirements.
4. Sign off the commit with `git commit -s`. Describe what changed and why, and say which checks ran. Use [CONTRIBUTING.md](../../../CONTRIBUTING.md#pull-requests) for the submission requirements.
