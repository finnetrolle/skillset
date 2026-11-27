"""Local Codex event readers. Keep transcript text out of exported structures."""

import datetime as dt
import hashlib
import json
import re
import sqlite3
import shlex
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

ISSUE = re.compile(r"\b(?:issue[\s#-]+|задач[а-я]*[\s#]+|карточк[а-я]*[\s#]+)(\d+(?:[.\-]\d+)+)\b", re.I)
CARD = re.compile(r"\bissue-(\d+(?:-\d+)+)(?=-[a-z]|\.md\b)", re.I)
EPIC = re.compile(r"ralph-epic(?:\]\([^)]*\))?\s*[#№]?\s*(\d+(?:\.\d+)?)(?![.\d])", re.I)
ROLE_ISSUE = re.compile(r"(?:implement|impl|verify|review|standards|spec)[_-](\d+(?:[_.]\d+)+)(?=/|$|[-_][a-z])", re.I)
COMPACT_ISSUE = re.compile(r"(?:implement|impl|verify|review|standards|spec)[_-](\d{3,6})(?=/|$|[-_][a-z])", re.I)
OVERFLOW = re.compile(r"context[ _-]*(?:window|length)[ _-]*exceeded|maximum context length|context_length_exceeded", re.I)
EXTERNAL = re.compile(
    r"(?:^|[;&|\n])[ \t]*(?:(?:bash|node)\s+)?(?:\./)?(?:scripts/)?"
    r"(pipeline-(?:verify|e2e|sonar)|gradlew?|playwright|sonar-scanner|npm|docker|git|check-run)(?=\s|$)",
    re.I,
)


def timestamp(value, zone=dt.timezone.utc):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        try:
            parsed = dt.datetime.fromisoformat(value)
            return (parsed if parsed.tzinfo else parsed.replace(tzinfo=zone)).timestamp()
        except ValueError:
            pass
    return None


def numeric(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def number(value):
    return ".".join(str(int(part)) for part in re.split(r"[._-]", str(value)))


def single(values):
    items = set(values)
    return next(iter(items)) if len(items) == 1 else None


def hints(text, epic=True):
    by_issue = [number(s) for regex in (ISSUE, CARD) for s in regex.findall(text)]
    by_epic = [number(s) for s in EPIC.findall(text)] if epic else []
    return single(by_issue), single(by_epic)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def records(path, coverage):
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            try:
                record = json.loads(line)
            except ValueError:
                coverage["unreadable_lines"] += 1
                continue
            if isinstance(record, dict) and isinstance(record.get("payload"), dict):
                yield record


@dataclass
class Session:
    id: str
    path: Path
    cwd: str = ""
    parent: str = ""
    role: str = ""
    source: str = ""
    created: float | None = None
    updated: float | None = None


@dataclass
class Turn:
    session: Session
    id: str
    root: str
    start: float
    finish: float
    window: int | None = None
    issue: str | None = None
    epic: str | None = None
    complete: bool = False
    aborted: bool = False
    duration: float | None = None
    model: str = ""
    modern: dict = field(default_factory=dict)
    legacy: list = field(default_factory=list)
    intervals: list = field(default_factory=list)
    actions: list = field(default_factory=list)
    markers: list = field(default_factory=list)
    source_issues: set = field(default_factory=set)

    def samples(self):
        return list(self.modern.values()) if self.modern else self.legacy


def catalog(home, coverage):
    db = home / "state_5.sqlite"
    index = {}
    if db.is_file():
        try:
            with sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True) as connection:
                parents = dict(connection.execute("SELECT child_thread_id,parent_thread_id FROM thread_spawn_edges"))
                cols = {r[1] for r in connection.execute("PRAGMA table_info(threads)")}
                keys = ["id", "rollout_path", "cwd", "source", "created_at", "updated_at"]
                keys += [k for k in ("agent_path", "agent_role", "attached_thread_parent_id") if k in cols]
                for values in connection.execute("SELECT " + ",".join(keys) + " FROM threads"):
                    r = dict(zip(keys, values))
                    if not r["rollout_path"]:
                        continue
                    item = Session(
                        r["id"], Path(r["rollout_path"]).expanduser(), r["cwd"] or "",
                        parents.get(r["id"]) or r.get("attached_thread_parent_id") or "",
                        r.get("agent_path") or r.get("agent_role") or "", r["source"] or "",
                        timestamp(r["created_at"]), timestamp(r["updated_at"]),
                    )
                    index[item.id] = item
        except sqlite3.Error:
            coverage["index_errors"] += 1
    if not index:
        for kind in ("sessions", "archived_sessions"):
            for path in (home / kind).rglob("rollout-*.jsonl"):
                item = session_from_path(path, coverage)
                if item:
                    index[item.id] = item
    return index


def session_from_path(path, coverage):
    try:
        with path.open(encoding="utf-8", errors="replace") as file:
            first = json.loads(file.readline())
        meta = first["payload"]
        if first["type"] != "session_meta" or not meta["id"]:
            return None
        src = meta.get("source", "")
        nested = src.get("subagent") if isinstance(src, dict) else None
        nested = nested.get("thread_spawn", {}) if isinstance(nested, dict) else {}
        return Session(
            meta["id"], path.resolve(), meta.get("cwd", "") or "",
            meta.get("parent_thread_id") or nested.get("parent_thread_id") or "",
            meta.get("agent_path") or nested.get("agent_path") or meta.get("agent_role") or "",
            json.dumps(src), timestamp(first.get("timestamp")), path.stat().st_mtime,
        )
    except (OSError, ValueError, KeyError, TypeError):
        coverage["unreadable_headers"] += 1
        return None


def agent_role(session):
    if "guardian" in session.source.lower():
        return "проверка разрешений"
    path = session.role.lower()
    for marker, role in (
        ("standards", "Standards"), ("spec", "Spec"), ("verify", "верификация"),
        ("implement", "реализация"), ("impl", "реализация"), ("builder", "реализация"),
        ("review", "ревью"), ("investigat", "исследование"),
    ):
        if marker in path:
            return role
    return "субагент" if session.parent or "subagent" in session.source else "основной агент"


@lru_cache
def catalog_issues(cwd):
    if not cwd:
        return {}
    directory = Path(cwd).expanduser().resolve()
    source = next((d / "specs" / "issues" for d in (directory, *directory.parents)
                   if (d / "specs" / "issues").is_dir()), None)
    aliases = {}
    if source:
        for path in source.glob("issue-*.md"):
            match = CARD.search(path.name)
            if not match:
                continue
            raw = match[1]
            normalized = number(raw)
            first, *remaining = normalized.split(".")
            for alias in {raw.replace("-", ""), first.zfill(2) + "".join(remaining)}:
                aliases.setdefault(alias, set()).add(normalized)
    return aliases


def issue_for_agent(session):
    direct = single(number(s) for s in ROLE_ISSUE.findall(session.role))
    if direct:
        return direct
    compact = set(COMPACT_ISSUE.findall(session.role))
    return single(issue for alias in compact for issue in catalog_issues(session.cwd).get(alias, ()))


def user_text(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(item.get("text", "") for item in content if isinstance(item, dict))
    return ""


def add_hints(turn, text):
    if text.lstrip().startswith(("<", "# AGENTS.md")):
        return
    issue, epic = hints(text[:8000])
    turn.epic = turn.epic or epic
    if not epic:
        turn.issue = turn.issue or issue


def add_interval(turn, start, stop, group):
    if start is not None and stop is not None and stop > start:
        turn.intervals.append((start, stop, group))


def command_action(turn, event, item, at):
    kind = item["type"]
    start = numeric(event.get("started_at_ms"))
    end = numeric(event.get("completed_at_ms"))
    start, end = (start / 1000 if start is not None else at,
                  end / 1000 if end is not None else at)
    duration = item.get("duration")
    if isinstance(duration, dict):
        seconds = (numeric(duration.get("secs")) or 0) + (numeric(duration.get("nanos")) or 0) / 1e9
        start = min(start, end - seconds)
    if kind in ("Reasoning", "AgentMessage"):
        add_interval(turn, start, end, "ai")
    elif kind == "CollabAgentToolCall":
        add_interval(turn, start, end, "harness")
    elif kind in ("CommandExecution", "McpToolCall", "FileChange", "ImageView", "WebSearch"):
        add_interval(turn, start, end, "tools")
    if kind == "CommandExecution" and item.get("source") != "unified_exec_interaction":
        command = item.get("command")
        if isinstance(command, list):
            command = (command[2] if len(command) == 3 and Path(command[0]).name in ("bash", "zsh", "sh")
                       and command[1].endswith("c") else shlex.join(map(str, command)))
        if isinstance(command, str) and command.strip():
            match = EXTERNAL.search(command)
            family = match[1].lower() if match else "shell"
            if family == "check-run" and "--source" in command and not turn.issue:
                source_part = command.split("--source", 1)[1].lstrip().split(maxsplit=1)
                if source_part:
                    issue, _ = hints(source_part[0], epic=False)
                    if issue:
                        turn.source_issues.add(issue)
            turn.actions.append((start, end, family, digest(command.strip()), item.get("exit_code")))
    elif kind == "UserMessage":
        add_hints(turn, user_text(item.get("content")))


def token_data(at, value, window):
    fields = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens",
              "output_tokens", "reasoning_output_tokens", "total_tokens")
    if not isinstance(value, dict):
        return None
    data = {name: numeric(value.get(name)) for name in fields}
    if data["total_tokens"] is None:
        if data["input_tokens"] is None or data["output_tokens"] is None:
            return None
        data["total_tokens"] = data["input_tokens"] + data["output_tokens"]
    return at, data, window


def read_turns(session, coverage):
    turns = {}
    pending = {}
    items = set()
    last_total = None
    current = None
    session_window = None
    role_issue = issue_for_agent(session)
    try:
        for event in records(session.path, coverage):
            p = event["payload"]
            category, kind = event.get("type"), p.get("type")
            at = timestamp(event.get("timestamp"))
            if category == "session_meta":
                session_window = numeric(p.get("context_window"))
                continue
            if at is None or (p.get("thread_id") and p["thread_id"] != session.id):
                continue
            if category == "event_msg" and kind == "task_started" and p.get("turn_id"):
                start = timestamp(p.get("started_at"))
                # Forks replay a completed parent prefix with synthetic event timestamps.
                if start is not None and session.created is not None and start < session.created - 2:
                    current = None
                    continue
                tid = p["turn_id"]
                current = turns.setdefault(tid, Turn(
                    session, tid, p.get("root_turn_id") or tid, at, at,
                    numeric(p.get("model_context_window")) or session_window, role_issue,
                ))
            turn = turns.get(p.get("turn_id")) if p.get("turn_id") else current
            if not turn:
                continue
            if not turn.complete:
                turn.finish = max(turn.finish, at)
            if category == "turn_context":
                turn.model = p.get("model") or turn.model
                turn.window = numeric(p.get("model_context_window")) or turn.window
            elif category == "event_msg" and kind in ("task_complete", "turn_aborted"):
                turn.complete = True
                turn.aborted = kind == "turn_aborted"
                if turn.aborted and OVERFLOW.search(json.dumps(p.get("reason"))):
                    if not any(name == "overflow" and abs(at - t) <= 2 for t, name, _ in turn.markers):
                        turn.markers.append((at, "overflow", category))

                duration = numeric(p.get("duration_ms"))
                turn.duration = duration / 1000 if duration is not None else None
            elif category == "token_usage_record":
                sample = token_data(at, p.get("usage"), turn.window)
                if sample:
                    turn.modern.setdefault(p.get("response_id") or at, sample)
            elif category == "event_msg" and kind == "token_count":
                info = p.get("info") or {}
                window = numeric(info.get("model_context_window")) or turn.window
                turn.window = window
                if turn.modern and window:
                    response = next(reversed(turn.modern))
                    sample_at, data, _ = turn.modern[response]
                    # The native token_count event supplements the usage record immediately before it.
                    last_usage = info.get("last_token_usage") or {}
                    if sample_at <= at <= sample_at + 2 and last_usage.get("input_tokens") == data["input_tokens"]:
                        turn.modern[response] = sample_at, data, window
                total = numeric((info.get("total_token_usage") or {}).get("total_tokens"))
                last = token_data(at, info.get("last_token_usage"), window)
                if last and total is not None and total != last_total:
                    turn.legacy.append(last)
                if total is not None:
                    last_total = total
            elif category == "event_msg" and kind == "item_completed":
                item = p.get("item") or {}
                key = (turn.id, item.get("id"))
                if item.get("type") and (key[1] is None or key not in items):
                    if key[1] is not None:
                        items.add(key)
                    command_action(turn, p, item, at)
            elif category in ("compacted", "context_compacted") or kind in ("compaction", "context_compacted"):
                if not any(old_kind != category + str(kind) and abs(at - old_at) <= 2
                           for old_at, name, old_kind in turn.markers if name == "compaction"):
                    turn.markers.append((at, "compaction", category + str(kind)))
            elif category == "error" or kind in ("error", "task_failed", "turn_failed"):
                details = json.dumps({k: p.get(k) for k in ("message", "codex_error_info", "code", "error")})
                if OVERFLOW.search(details):
                    turn.markers.append((at, "overflow", category))
            elif category == "response_item":
                if kind == "message" and p.get("role") == "user":
                    add_hints(turn, user_text(p.get("content")))
                elif kind == "function_call_output" and p.get("name") == "goal_objective":
                    add_hints(turn, user_text(p.get("output")))
                if kind in ("function_call", "custom_tool_call") and p.get("call_id"):
                    pending[p["call_id"]] = (turn, at, p.get("name", ""))
                elif kind in ("function_call_output", "custom_tool_call_output") and p.get("call_id") in pending:
                    owner, start, name = pending.pop(p["call_id"])
                    wait = name in {"wait_agent", "wait_threads", "sleep", "wait"}
                    category = "harness" if wait or name in {"spawn_agent", "send_message", "list_agents", "followup_task"} else "tools"
                    add_interval(owner, start, at, category)
                    if wait:
                        owner.actions.append((start, at, "wait", "", None))
    except OSError:
        coverage["unreadable_rollouts"] += 1
    for turn in turns.values():
        if not turn.issue and not turn.epic:
            turn.issue = single(turn.source_issues)
    return list(turns.values())
