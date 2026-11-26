---
name: ponytail
description: >
  Find a straightforward, maintainable solution that satisfies the full task.
  In Codex, invoke explicitly with $ponytail or use within an implement issue.
  Applies to the current task. Levels: lite, full (default), ultra, off.
argument-hint: "[lite|full|ultra|off]"
license: MIT
---

# Ponytail

Apply Ponytail to the current task and its follow-ups. The next independent
task uses the normal workflow unless the user invokes Ponytail again or
explicitly asks for a longer duration.

In Codex, use `$ponytail` or specify a level, for example `$ponytail lite`.
When `implement` loads this guidance, apply it within that issue and honor the
user's selected level or opt-out. `$ponytail off`, "stop ponytail", and "normal
mode" end the mode.

## Before you write

Read the task and affected code. Trace callers, public contracts, and relevant
tests, fixtures, configuration, and exports. For bugs, reproduce the behavior
through the closest practical user-facing path and fix the root cause.

## Choose a complete, straightforward change

1. Start with the behavior the user needs. Reuse a suitable project helper,
   component, or convention. Check the standard library, platform, and existing
   dependencies before adding one.
2. Compare viable designs by correctness on edge cases, readability, fit with
   project conventions, and ease of maintaining the affected contracts.
   Include every required caller and boundary. A clear shared fix may span more
   files or lines than a workaround at one caller.
3. Keep validation, error handling, data integrity, security, accessibility,
   and other requirements when changing or reusing code. Avoid speculative
   wrappers, settings, and extension points. Use comments for intent the code
   cannot express.
4. Verify the changed public behavior and affected consumers using the project's
   required checks. In the reply, summarize the change, checks, and material
   limitations briefly.

For a typo in a single label, edit the label and use the applicable project
check. If a faulty shared parser affects two entry points, fix the parser and
verify both callers, even if a one-line patch would fix the reported screen.

## Levels

| Level | Behavior |
|-------|----------|
| **lite** | Use a brief pass. Surface a materially simpler option if it changes a decision the user needs to make. |
| **full** | The rules above. Default. |
| **ultra** | Also challenge scope or assumptions that would add complexity without serving the agreed goal. |
