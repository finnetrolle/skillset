# Maintainability across two successive changes

Choose two concrete changes to the same seam from requirements, backlog or
recent work. Explain why the second follows the first. Pin the starting state
and use existing revisions, or apply bounded changes in a disposable copy when
the review scope allows it. Keep that copy and its test data local.

1. Verify the first change through public entry points. Save its exact state,
   the commands, fixtures, expected outcomes and actual results. Derive the
   expected outcomes from the requirements or existing public contracts.
2. Apply the second change on top of the first and inspect the diff between
   those states and the affected consumers. Name the contracts the second
   change adds, changes or puts at risk. For each, identify the consumer and
   observable effect. Check applicable interfaces, data or state invariants,
   error behavior and compatibility with existing callers.
3. Run the same checks for the first change with the same fixtures and
   expectations on the combined state. Run checks that establish the second
   change took effect. An intentional contract change needs evidence of the
   agreed change and a separate compatibility check where required. Keep the
   original results visible.

Report the two states, contracts and consumers, and the before/after outcomes
of the first checks. Include the commands and evidence locations. Identify
any failure already present in the first state before attributing a regression
to the second change. If an experiment or check cannot run, record the reason
and distinguish code-based impact predictions from observed outcomes. Use the
observed spread across contracts and regressions to support readiness findings.

Method reference [Dexter Horthy on evolving software across requirements](https://ai.engineer/code/2026/talks/dexter-horthy).
