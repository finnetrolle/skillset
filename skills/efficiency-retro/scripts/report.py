"""Collect local Codex work statistics for an efficiency retrospective."""

import argparse
import datetime as dt
import json
import math
import os
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from functools import lru_cache
from zoneinfo import ZoneInfo

from telemetry import agent_role, catalog, hints, number, read_turns, session_from_path, timestamp


class UsageError(ValueError):
    pass


@dataclass(frozen=True)
class Piece:
    turn: object
    root: str
    start: float
    stop: float
    issue: str | None
    epic: str | None
    role: str
    include_stop: bool
    repo: str | None


def contained(path, repo):
    return bool(path and Path(path).expanduser().resolve().is_relative_to(repo))


def merged(spans):
    result = []
    for start, stop in sorted(spans):
        if start >= stop:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(stop, result[-1][1]))
        else:
            result.append((start, stop))
    return result


def seconds(spans):
    return sum(stop - start for start, stop in merged(spans))


def clip(spans, lo, hi):
    return [(max(lo, start), min(hi, stop)) for start, stop in spans if stop > lo and start < hi]


@lru_cache
def project_of(cwd):
    if not cwd:
        return None
    root = Path(cwd).expanduser().resolve()
    return next((str(path) for path in (root, *root.parents) if (path / ".git").exists()), None)


def root_id(ident, index):
    seen = set()
    while ident not in seen and ident in index and index[ident].parent:
        seen.add(ident)
        ident = index[ident].parent
    return ident


def resolve_sessions(values, index, coverage):
    found = set()
    for value in values:
        path = Path(value).expanduser()
        if path.suffix == ".jsonl" and path.is_file():
            session = session_from_path(path, coverage)
            if not session:
                raise UsageError("The supplied rollout header is unreadable.")
            if session.id in index:
                index[session.id].path = session.path
            else:
                index[session.id] = session
            found.add(session.id)
            continue
        matches = [i for i in index if i.startswith(value)]
        if len(matches) != 1:
            raise UsageError(f"Session prefix has {len(matches)} matches. Use the full UUID or a rollout path.")
        found.add(matches[0])
    return found


def date_limit(value, zone, end=False):
    if value is None:
        return float("inf") if end else float("-inf")
    if len(value) == 10 and end:
        return dt.datetime.combine(dt.date.fromisoformat(value) + dt.timedelta(days=1), dt.time(), zone).timestamp()
    out = timestamp(value, zone)
    if out is None:
        raise UsageError("Dates must use YYYY-MM-DD or ISO 8601.")
    return out


def manual_windows(path, index, coverage, zone):
    if not path:
        return []
    data = json.loads(path.read_text())
    if not isinstance(data, list):
        raise UsageError("--labels expects a JSON array of labelled intervals.")
    result = []
    for row in data:
        if not isinstance(row, dict) or not row.get("session") or not row.get("from") or not row.get("to"):
            raise UsageError("Each label requires session, from and to.")
        ident = next(iter(resolve_sessions([str(row["session"])], index, coverage)))
        lo, hi = date_limit(row["from"], zone), date_limit(row["to"], zone, end=True)
        if lo >= hi:
            raise UsageError("Label intervals must have a positive duration.")
        issue = number(row["issue"]) if row.get("issue") else None
        epic = number(row["epic"]) if row.get("epic") else None
        role = row.get("role")
        if role is not None and (not isinstance(role, str) or len(role) > 48 or "\n" in role):
            raise UsageError("Label roles must be short, single-line strings.")
        result.append((ident, lo, hi, issue, epic, role))
    return result


def inferred_epic(issue):
    return issue.rpartition(".")[0] if issue else None


def labelled_pieces(turns, index, selected, windows, lo, hi, issues, epics, repo, coverage):
    owners = {t.id: t.session.id for t in turns}
    run_epics = {t.root: t.epic for t in turns if t.root == t.id and t.epic}
    known = defaultdict(lambda: defaultdict(list))
    for t in turns:
        if t.issue:
            known[t.root][t.issue].append((t.start, t.finish))
    pieces = []
    for t in turns:
        resolved = root_id(owners.get(t.root) or t.session.id, index)
        if selected:
            owner = t.session.id
            ancestry = {owner, resolved}
            while owner in index and (parent := index[owner].parent) and parent not in ancestry:
                owner = parent
                ancestry.add(owner)
            if not selected.intersection(ancestry):
                continue
        start, stop = max(lo, t.start), min(hi, t.finish)
        if start > stop or (start == stop and not lo <= start < hi):
            continue
        issue_windows = [] if t.issue else [
            (issue, a, b)
            for issue, spans in known[t.root].items()
            for a, b in merged(spans)
            if a < stop and b > start
        ]
        custom = [r for r in windows if r[0] in (t.session.id, resolved) and r[1] < stop and r[2] > start]
        cut = {start, stop}
        for _, a, b, *_ in [*issue_windows, *custom]:
            cut.update((max(start, a), min(stop, b)))
        cut = sorted(cut)
        for a, b in (list(zip(cut, cut[1:])) if len(cut) > 1 else [(start, stop)]):
            matching = [r for r in custom if r[1] <= a < r[2]]
            # Conflicting explicit intervals must be fixed instead of silently reassigned.
            manual = {r[3:] for r in matching}
            if len(manual) > 1:
                raise UsageError("Label intervals conflict for a selected session.")
            manual_issue, manual_epic, manual_role = next(iter(manual), (None, None, None))
            possible = {i for i, begin, end in issue_windows if begin <= a < end}
            issue = manual_issue or t.issue or (next(iter(possible)) if len(possible) == 1 else None)
            epic = manual_epic or t.epic or run_epics.get(t.root) or inferred_epic(issue)
            if issues and issue not in issues:
                if issue is None:
                    coverage["unattributed_segments"] += 1
                continue
            if epics and epic not in epics:
                continue
            pieces.append(Piece(t, resolved, a, b, issue, epic, manual_role or agent_role(t.session),
                                b == t.finish and b < hi, str(repo) if repo else project_of(t.session.cwd)))
    return pieces


def window_contains(piece, value):
    return piece.start <= value < piece.stop or value == piece.stop and piece.include_stop


def percentiles(points):
    if not points:
        return None
    values = sorted(points)
    return {
        "samples": len(values),
        "p50_pct": round(values[math.ceil(len(values) * .5) - 1], 2),
        "p95_pct": round(values[math.ceil(len(values) * .95) - 1], 2),
        "peak_pct": round(values[-1], 2),
        "at_least_90_pct": sum(x >= 90 for x in values),
    }


def summarize(pieces):
    token_fields = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens",
                    "output_tokens", "reasoning_output_tokens", "total_tokens")
    turns = {(p.turn.session.id, p.turn.id): p.turn for p in pieces}
    samples = [(p.turn, sample) for p in pieces for sample in p.turn.samples()
               if window_contains(p, sample[0])]
    totals = {
        key: sum(values) if (values := [s[1][key] for _, s in samples if s[1][key] is not None]) else None
        for key in token_fields
    }
    paired = [s[1] for _, s in samples
              if s[1]["input_tokens"] is not None and s[1]["cached_input_tokens"] is not None]
    input_measured = sum(x["input_tokens"] for x in paired)
    cached = sum(x["cached_input_tokens"] for x in paired)
    context_samples = [(s[1]["input_tokens"], s[2] or t.window) for t, s in samples
                       if s[1]["input_tokens"] is not None and (s[2] or t.window)]
    context = percentiles([100 * i / limit for i, limit in context_samples])
    if context:
        context["peak_input_tokens"] = max(i for i, _ in context_samples)
        context["reported_windows"] = sorted({limit for _, limit in context_samples})
    activity = [(p.start, p.stop) for p in pieces]
    by_category = defaultdict(list)
    by_turn = defaultdict(list)
    agents = defaultdict(list)
    actions = []
    named_commands = defaultdict(list)
    markers = Counter()
    for p in pieces:
        agents[p.turn.session.id].append((p.start, p.stop))
        by_turn[(p.turn.session.id, p.turn.id)].append((p.start, p.stop))
        for a, b, category in p.turn.intervals:
            by_category[category].extend(clip([(a, b)], p.start, p.stop))
        actions.extend(x for x in p.turn.actions if window_contains(p, x[0]))
        for start, end, family, fingerprint, _ in p.turn.actions:
            if fingerprint:
                named_commands[family].extend(clip([(start, end)], p.start, p.stop))
        markers.update(name for at, name, _ in p.turn.markers if window_contains(p, at))
    known_intervals = [x for spans in by_category.values() for x in spans]
    reported_turns = [t.duration for key, t in turns.items()
                      if t.duration is not None and merged(by_turn[key]) == [(t.start, t.finish)]]
    active = seconds(activity)
    command_counts = Counter((family, key) for _, _, family, key, _ in actions if key)
    loops = Counter(family for _, _, family, _, _ in actions)
    failures = Counter(family for _, _, family, key, code in actions
                       if key and isinstance(code, int) and code != 0)
    repeats = Counter()
    for (family, _), count in command_counts.items():
        if count > 1:
            repeats[family] += count - 1
    return {
        **totals,
        "requests": len(samples),
        "requests_with_cache_data": len(paired),
        "cache_denominator_input_tokens": input_measured if paired else None,
        "uncached_measured_input_tokens": input_measured - cached if paired else None,
        "cache_hit_pct": round(100 * cached / input_measured, 2) if input_measured else None,
        "context": context,
        "compactions_observed": markers["compaction"],
        "overflows_observed": markers["overflow"],
        "turns": len(turns),
        "turns_with_usage": len({(t.session.id, t.id) for t, _ in samples}),
        "turns_with_current_usage_format": len({(t.session.id, t.id) for t, _ in samples if t.modern}),
        "complete_turns": sum(t.complete for t in turns.values()),
        "aborted_turns": sum(t.aborted for t in turns.values()),
        "turns_with_complete_duration_measurement": len(reported_turns),
        "sum_reported_turn_seconds": round(sum(reported_turns), 3) if reported_turns else None,
        "elapsed_span_seconds": round(max(p.stop for p in pieces) - min(p.start for p in pieces), 3) if pieces else None,
        "active_wall_seconds": round(active, 3) if pieces else None,
        "sum_agent_active_seconds": round(sum(seconds(x) for x in agents.values()), 3) if pieces else None,
        "ai_observed_wall_seconds": round(seconds(by_category["ai"]), 3) if by_category["ai"] else None,
        "harness_observed_wall_seconds": round(seconds(by_category["harness"]), 3) if by_category["harness"] else None,
        "tools_observed_wall_seconds": round(seconds(by_category["tools"]), 3) if by_category["tools"] else None,
        "observed_categories_overlap_seconds": round(sum(seconds(x) for x in by_category.values()) -
                                                     seconds(known_intervals), 3),
        "unclassified_active_seconds": round(max(0.0, active - seconds(known_intervals)), 3) if pieces else None,
        "command_wall_seconds_by_family": {k: round(seconds(v), 3) for k, v in named_commands.items() if v},
        "commands_by_family": dict(loops),
        "nonzero_commands_by_family": dict(failures),
        "repeated_exact_commands_by_family": dict(repeats),
    }


def group(pieces, by):
    batches = defaultdict(list)
    for piece in pieces:
        batches[by(piece)].append(piece)
    return [{"key": list(key) if isinstance(key, tuple) else key, **summarize(batch)}
            for key, batch in sorted(batches.items(), key=lambda pair: str(pair[0]))]


def manifest_paths(root):
    if root.is_file():
        yield root
        return
    excluded = {"fixtures", "node_modules", "build", ".git", "playwright-report", "test-results"}
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in excluded]
        if "manifest.json" in files:
            yield Path(base) / "manifest.json"


def candidate_manifests(repos, evidence):
    roots = [(p.expanduser().resolve(), None) for p in evidence]
    roots.extend((Path(repo) / ".acceptance-evidence", repo) for repo in repos)
    seen = set()
    for root, repo in roots:
        for path in manifest_paths(root):
            key = path.resolve()
            if key not in seen:
                seen.add(key)
                yield path, repo


def manifest_results(evidence, pieces, coverage):
    attempts, reused, seen = [], [], set()
    occupied = merged([(p.start, p.stop) for p in pieces])
    known = defaultdict(list)
    repos = sorted({p.repo for p in pieces if p.repo})
    for p in pieces:
        if p.issue:
            known[(None, p.issue)].append((p.start, p.stop))
            if p.repo:
                known[(p.repo, p.issue)].append((p.start, p.stop))
    known = {issue: merged(spans) for issue, spans in known.items()}
    for path, repo in candidate_manifests(repos, evidence):
        try:
            m = json.loads(path.read_text())
            if not isinstance(m, dict) or not isinstance(m.get("stages"), list):
                continue
            config = m.get("config") or {}
            issue, _ = hints(str(config.get("source") or ""), epic=False)
            for step in m["stages"]:
                if not isinstance(step, dict) or step.get("gate") not in ("verify", "e2e", "sonar"):
                    continue
                a, b = timestamp(step.get("startedAt")), timestamp(step.get("finishedAt"))
                if a is None or b is None or b < a:
                    continue
                candidates = known.get((repo, issue), []) if issue else occupied if repo is None else []
                if step.get("reusedFrom"):
                    key = (step["gate"], step.get("reusedFrom"), m.get("startedAt"))
                    if key in seen:
                        continue
                    seen.add(key)
                    applied = timestamp(m.get("startedAt"))
                    if applied is not None and any(s <= applied <= t for s, t in candidates):
                        reused.append({"gate": step["gate"], "issue": issue, "repo": repo})
                    continue
                key = (step["gate"], a, b, step.get("log"))
                if key in seen:
                    continue
                seen.add(key)
                allowed = clip(candidates, a, b)
                if not allowed:
                    if seconds(clip(occupied, a, b)):
                        coverage["unlinked_manifest_stages"] += 1
                    continue
                milliseconds = step.get("durationMs")
                attempts.append({
                    "gate": step["gate"], "mode": step.get("mode"), "issue": issue, "repo": repo,
                    "started": a, "finished": b, "wall_seconds_in_scope": round(seconds(allowed), 3),
                    "reported_seconds_whole_stage": milliseconds / 1000 if isinstance(milliseconds, (int, float)) else None,
                    "exit_code": step.get("exitCode"), "result": step.get("result"), "manifest": str(path),
                    "intervals": allowed,
                })
        except (ValueError, TypeError, OSError, AttributeError):
            coverage["unreadable_manifests"] += 1
    grouped = defaultdict(list)
    for a in attempts:
        grouped[(a["repo"] or "", a["issue"] or "", a["gate"], a["mode"] or "")].append(a)
    totals = []
    for (repo, issue, gate, mode), group_rows in sorted(grouped.items()):
        totals.append({
            "repo": repo or None, "issue": issue or None, "gate": gate, "mode": mode or None,
            "attempts": len(group_rows), "repetitions": len(group_rows) - 1,
            "nonzero_exits": sum(isinstance(a["exit_code"], int) and a["exit_code"] != 0 for a in group_rows),
            "wall_seconds": round(seconds([s for a in group_rows for s in a["intervals"]]), 3),
        })
    return {
        "wall_seconds": round(seconds([s for a in attempts for s in a["intervals"]]), 3) if attempts else None,
        "by_gate": totals, "reused_stages": reused,
        "attempts": [{k:v for k,v in a.items() if k != "intervals"} for a in sorted(attempts, key=lambda a: a["started"])],
    }


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def main(argv=None):
    p = Parser(description=__doc__)
    p.add_argument("--session", action="append", default=[], help="Codex UUID, unique prefix or JSONL path")
    p.add_argument("--epic", action="append", default=[])
    p.add_argument("--issue", action="append", default=[])
    p.add_argument("--repo", type=Path, help="Repository scope and default gate manifests")
    p.add_argument("--from", dest="start", help="ISO timestamp or local date, inclusive")
    p.add_argument("--to", dest="stop", help="ISO timestamp exclusive, or last local date inclusive")
    p.add_argument("--timezone", default="Europe/Moscow")
    p.add_argument("--evidence", type=Path, action="append", default=[], help="Trusted runner manifest or directory")
    p.add_argument("--labels", type=Path, help="JSON attribution of ambiguous time intervals")
    p.add_argument("--codex-home", type=Path, default=Path.home()/".codex")
    p.add_argument("--output", type=Path, required=True, help="Processed JSON output path")
    a = p.parse_args(argv)
    if not (a.session or a.epic or a.issue or a.start or a.stop):
        current = os.environ.get("CODEX_THREAD_ID")
        if not current:
            raise UsageError("Select a session, epic, issue or time period. Use --help.")
        a.session = [current]
    zone = ZoneInfo(a.timezone)
    lo, hi = date_limit(a.start, zone), date_limit(a.stop, zone, end=True)
    if lo >= hi:
        raise UsageError("The end of the interval must be after its start.")
    repo = a.repo.expanduser().resolve() if a.repo else Path.cwd() if (a.epic or a.issue) else None
    if repo and not repo.is_dir():
        raise UsageError("The repository path must be a directory.")
    issues = {number(i) for i in a.issue}
    epics = {number(e) for e in a.epic}
    coverage = Counter()
    index = catalog(a.codex_home.expanduser(), coverage)
    items = resolve_sessions(a.session, index, coverage)
    selected = {root_id(i, index) for i in items}
    windows = manual_windows(a.labels.expanduser() if a.labels else None, index, coverage, zone)
    roots = [index[i] for i in selected if i in index]
    if roots and not repo:
        repos = {Path(t.cwd).resolve() for t in roots if t.cwd and (Path(t.cwd) / ".acceptance-evidence").is_dir()}
        if len(repos) == 1:
            repo = repos.pop()
    min_date = min((i.created for i in roots if i.created), default=lo)
    max_date = max((i.updated for i in roots if i.updated), default=hi)
    home_dirs = {i.cwd for i in roots if i.cwd}
    turns = []
    for session in index.values():
        if repo and not contained(session.cwd, repo):
            continue
        if session.updated is not None and session.updated < lo:
            continue
        if session.created is not None and session.created >= hi:
            continue
        if selected and root_id(session.id, index) not in selected:
            if ("guardian" not in session.source.lower() or session.cwd not in home_dirs or
                (session.updated is not None and session.updated < min_date) or
                (session.created is not None and session.created > max_date)):
                continue
        coverage["rollouts_selected"] += 1
        turns.extend(read_turns(session, coverage))
    pieces = labelled_pieces(turns, index, items, windows, lo, hi, issues, epics, repo, coverage)
    coverage["rollouts_with_attribution"] = len({piece.turn.session.id for piece in pieces})
    loops = {(p.repo or "", p.issue or "без карточки", p.role, p.turn.session.id, p.turn.id) for p in pieces}
    role_turns = Counter()
    for project, issue, role, _, _ in loops:
        if role in ("реализация", "верификация", "Standards", "Spec", "ревью"):
            role_turns[(project, issue, role)] += 1
    report = {
        "scope": {"sessions": sorted(items), "epics": sorted(epics), "issues": sorted(issues),
                  "from": a.start, "to": a.stop, "timezone": a.timezone,
                  "repo": str(repo) if repo else None},
        "coverage": dict(coverage),
        "overall": summarize(pieces),
        "by_session": group(pieces, lambda x: x.root),
        "by_epic": group(pieces, lambda x: (x.repo or "", x.epic or "не определён")),
        "by_issue": group(pieces, lambda x: (x.repo or "", x.epic or "не определён", x.issue or "без карточки")),
        "by_agent": group(pieces, lambda x: (x.turn.session.id, x.role)),
        "by_role": group(pieces, lambda x: x.role),
        "by_model": group(pieces, lambda x: x.turn.model or "не определена"),
        "issue_by_role": group(pieces, lambda x: (x.repo or "", x.issue or "без карточки", x.role)),
        "ralph_observed": [{"repo": project or None, "issue": issue, "role": role, "turns": count, "repeat_turns": count - 1}
                           for (project, issue, role), count in sorted(role_turns.items())],
        "external": manifest_results(a.evidence, pieces, coverage),
    }
    report["coverage"] = dict(coverage)
    target = a.output.expanduser()
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print("status: " + ("ok" if pieces else "empty"))
    print("report: " + json.dumps(str(target), ensure_ascii=False))
    print(f"turns: {report['overall']['turns']}")
    print(f"requests: {report['overall']['requests']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError) as error:
        print("status: error")
        print("message: " + json.dumps(str(error), ensure_ascii=False))
        sys.exit(2)
