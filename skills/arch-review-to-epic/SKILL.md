---
name: arch-review-to-epic
description: >
  Review a project's architecture against its normative sources and return
  evidence-backed findings. Use for architecture reviews ("архитектурное ревью",
  "проанализируй проект" in an architectural context). Turn findings into an epic
  and issues when the user requests backlog work ("создай эпик из замечаний").
  Single-PR reviews and issue implementation use their own workflows.
---

# Arch Review to Epic

## Choose the requested outcome

Treat the reviewed checkout as read-only throughout this workflow. Keep any
temporary experiment in an isolated copy.

- For an architecture review or project analysis, follow the review below and
  stop after the evidence-backed report. Read the existing backlog for context.
  Leave repository and tracker items untouched.
- For an epic or issues requested from findings, use the existing review and
  read the [backlog workflow](references/backlog.md). Gather targeted missing
  evidence as needed.
- For a request that includes both outcomes, complete the review first and then
  prepare the backlog proposal. Publish only when the approval gate in the
  backlog workflow is satisfied.

## Architectural review

### 1. Gather context before judging

Read, do not sample:

- Repository instructions (AGENTS.md, CONTRIBUTING) - they encode local constraints.
- The normative source: spec/, requirements, ADRs. This is the yardstick. A finding without a normative reference is judgment and must be labeled as such.
- All production code (for a small codebase) or the modules in scope plus their callers (for a large one).
- All tests - to know what is verified versus merely claimed.
- Build config, debt registries (e.g. sonar_problems.md), and the work-item registry (spec/WORK_ITEMS.md, backlog, tracker).
- Runtime/delivery artifacts when they exist (Dockerfile, CI, logging config).

### 2. Review dimensions

Evaluate in this order; each dimension yields findings of a distinct kind:

1. **Spec conformance.** For every requirement declared in scope for the current stage: implemented? unimplemented? partially implemented? The diff between declared scope and actual scope is usually the biggest finding.
2. **Core path correctness.** Data path, error paths, edge cases, protocol rules (e.g. hop-by-hop headers, streaming, backpressure).
3. **Verification gaps.** Behaviors the spec demands as acceptance criteria but that no test exercises (especially E2E/streaming/cancellation/security-leak classes). A spec criterion without a test is a finding even when the code looks correct.
4. **Operational posture.** Timeouts, health probes, graceful shutdown, observability (metrics/traces/structured logs), secret hygiene.
5. **Future-stage readiness.** Whether current seams support the next stage without rework - praise or warn, do not demand premature abstraction.
6. **Process gaps.** Scope items that are neither implemented nor tracked in the backlog registry. Untracked gaps are how a stage gets declared "done" while incomplete.

For a consequential seam with a grounded follow-up change, use the
[two-change maintainability check](references/sequential-changes.md). Include
the affected contracts and repeated verification in next-stage readiness.

### 3. Findings discipline

Every finding must carry:

- **What** and **why it is a problem** (one sentence each).
- **Where**: `file:line` or the absence of a file/test.
- **Normative source**: spec requirement ID, repo instruction, or an explicit "judgment, no spec" label.
- **Class**, one of: `code-defect` (implemented wrong), `missing-behavior` (spec'd, not implemented), `unverified` (implemented, no test), `untracked` (spec'd, absent from backlog), `nit` (minor), `decision` (human-owned choice).

Never state a library default you are not sure of. Phrase as "not configured explicitly; library defaults apply; spec demands explicit policy".

### 4. Review output format

Deliver in this order:

1. **Verdict** - one paragraph: is the architecture sound, where are the real risks.
2. **What is good** - name concrete decisions worth keeping; protects them from refactor churn.
3. **Findings by severity** - a table (severity, finding, where, requirement ID), critical first. Group nits separately.
4. **Process gaps** - backlog registry holes.
5. **Readiness for next stage** - which seams will hold, which will break.
6. **Recommendations** - ordered by leverage and by what unblocks other work, not by severity alone.

If the normative source is missing, agree on what to review against before
issuing a verdict.
