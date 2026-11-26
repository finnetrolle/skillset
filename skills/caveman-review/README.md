# caveman-review

Concise PR comments from existing review findings.

## What it does

Adds a verified location, the observed problem, its impact, and an actionable
fix when supported. Use one line for a straightforward finding and keep the
conditions and evidence for a complex finding. State uncertain findings
as questions or hypotheses. The review and its checks happen before formatting.

## How to invoke

```
$caveman-review Format the findings below as PR comments.
```

## Example output

> `accounts.ts:42` `lookupUser()` can return `undefined` for an unknown ID, so
> the handler fails with 500 when it reads `user.email`. Return the existing 404 first.

## See also

- [SKILL.md](./SKILL.md) - full instructions and examples
- [Skillset README](../../README.md) - repository overview and installation
