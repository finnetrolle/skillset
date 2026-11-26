---
name: caveman-review
description: >
  Format existing code-review findings as concise PR comments. Keep the location,
  failure conditions, consequences, and supporting evidence. In Codex, invoke
  explicitly with $caveman-review.
---

# Caveman Review

Apply this style to the current set of findings. When asked to perform a review
and format the result, first complete the review and its checks under the
project's rules and the user's requirements. When asked for formatting, use
the findings already available. If the review found no issues, report that
result. If the review is missing, ask for it.

## Format the findings

- Put each confirmed finding at its verified location in the diff. Describe
  the condition, observable problem and impact, then give an actionable fix
  when the evidence supports one. Keep the original severity and exact symbols.
- A simple defect can fit on one line. Use a paragraph or more when several
  conditions, a cross-file path, or technical evidence are needed to explain the
  impact. Preserve the design rationale, security references, or test evidence
  the author needs to evaluate and fix it.
- State uncertainty as a question or a hypothesis. Specify what observation
  would confirm it. Keep the evidence and certainty as supplied by the review.
- Follow the project's formatting conventions where specified. Use plain `file:line`
  for a stand-alone draft. Return comment text for the user to use.

## Examples

> `accounts.ts:42` `lookupUser()` can return `undefined` for an unknown ID, so
> the handler fails with 500 when it reads `user.email`. Return the existing 404 first.

> `checkout.ts:61` Concurrent requests through `CheckoutController` can both
> enter `checkout()` and read the same cart as `OPEN` before either updates it.
> Each request then calls `reserve()`, so the same cart reserves inventory twice.
> A two-request test observed two reservations. Conditionally claim the cart
> and reserve inventory only for the winner in the same transaction.

> `invoice.ts:107` Can `publish()` fail after the invoice commits? If so, retrying
> the request may create another invoice. Check whether the retry uses the same
> idempotency key.
