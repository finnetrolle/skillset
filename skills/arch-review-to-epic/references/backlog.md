# Create an epic and issues from architecture findings

Use this workflow when the user requests backlog work. Read and apply
[`epic-to-issues`](../../epic-to-issues/SKILL.md) for decomposition,
readiness, the proposal and approval gate, publication, and validation.

## Prepare the proposal

Keep the exact review and evidence as the source. Follow the project's tracker
adapter for IDs, statuses, estimates, links, and completion rules. Use a
representative epic and two child issues as examples when available.

Map findings to independently verifiable outcomes.

- `code-defect` and `missing-behavior` become vertical issues. Include a
  companion verification gap in the same issue when it covers the same behavior.
- `unverified` becomes a test-only issue when the behavior is implemented.
  If its test later reveals a distinct defect, track the fix separately.
- `untracked` gets an issue and the applicable registry entry. A `nit`
  can be proposed as optional cleanup.
- `decision` is recorded with an owner, options, and a recommended baseline.
  Put it inside its owning issue when local; propose a separate decision item
  when it changes issue boundaries or has a different owner.

Group issues by concern, such as reliability or observability. Include a
finding-to-issue coverage table. Give every finding one disposition, with a
reason for anything deferred, optional, or outside this backlog's scope.
Show hard blockers as dependencies and preferred order in the epic prose.
Use real IDs in dependency fields once the tracker or project assigns them.

## Apply the publication gate

Present the epic, proposed issues, coverage, dependencies, open decisions,
and intended destinations. Wait for approval unless the user has already
authorized publishing this exact decomposition now. Resolve decisions that
materially change issue boundaries before publishing. Record those blockers
in the proposal with their owners.

After approval, use the project's tracker adapter to publish in dependency
order and update the registry in the same change set. Preserve backlog history.
Include the review source and date, decomposition map, requirements, non-goals,
acceptance criteria, decision owners, and child checklist. For each issue,
record its parent, status, outcome, estimate range and confidence, dependencies,
branch if required, and requirement-linked acceptance criteria. Apply the
project's readiness rules. Use a draft status for an epic with unresolved
scope decisions, and record those decisions with their owners.

Run the project's validator when available. Report the actual artifact links,
validator result, runnable frontier, finding coverage, and outstanding
decisions. For a proposal awaiting approval, report the draft and its status.
