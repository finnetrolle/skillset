"""Public report CLI over synthetic local histories; no real session data."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "skills/skill-usage-report/scripts/report.py"


def codex_history(codex, start, cwd, records):
    codex.mkdir()
    rollout = codex / "rollout.jsonl"
    rollout.write_text("\n".join(json.dumps(row) for row in records))
    with sqlite3.connect(codex / "state_5.sqlite") as db:
        db.execute("CREATE TABLE threads (id,rollout_path,cwd,git_origin_url,updated_at,created_at)")
        db.execute("INSERT INTO threads VALUES (?,?,?,?,?,?)", ("task", str(rollout), cwd, None, start + 20, start))
        db.execute("CREATE TABLE thread_spawn_edges (child_thread_id,parent_thread_id)")
    with sqlite3.connect(codex / "thread_history_1.sqlite") as db:
        db.execute("CREATE TABLE thread_turns (thread_id,turn_id,started_at,completed_at)")
        db.execute("INSERT INTO thread_turns VALUES (?,?,?,?)", ("task", "turn", start, start + 20))


class UsageReportCLI(unittest.TestCase):
    def run_codex_fixture(self, start, records):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            codex = root / "codex"
            codex_history(codex, start, "/fixture/project", records)
            output = root / "report.json"
            command = [sys.executable, str(SCRIPT), "--from", "2026-10-07", "--to", "2026-10-07",
                       "--codex-home", str(codex), "--claude-home", str(root / "empty"), "--json", str(output), "--all"]
            result = subprocess.run(command, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(output.read_text()), result.stdout

    def test_system_skill_and_all_scope_are_visible_without_double_counting(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            codex = root / "codex"
            claude = root / "claude"
            projects = claude / "projects/fixture"
            projects.mkdir(parents=True)
            start = 1791378000
            records = [
                {"timestamp": start, "type": "event_msg", "payload": {"type": "task_started", "turn_id": "turn"}},
                {"timestamp": start + 1, "type": "response_item", "payload": {"type": "function_call", "arguments": 'cat /fixture/.codex/skills/.system/skill-creator/SKILL.md'}},
                {"timestamp": start + 2, "type": "response_item", "payload": {"type": "function_call", "arguments": 'cat /fixture/.codex/skills/.system/skill-creator/SKILL.md'}},
                {"timestamp": start + 3, "type": "token_usage_record", "payload": {"turn_id": "turn", "response_id": "response", "usage": {"total_tokens": 42}}},
            ]
            codex_history(codex, start, "/fixture/documents", records)
            (projects / "session.jsonl").write_text("\n".join(json.dumps(row) for row in [
                {"type": "user", "timestamp": start, "cwd": "/fixture/documents", "message": {"content": "Make a document"}},
                {"type": "assistant", "timestamp": start + 1, "message": {"id": "message", "content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "documents"}}]}},
                {"type": "assistant", "timestamp": start + 5, "message": {"id": "result", "usage": {"input_tokens": 7, "output_tokens": 3}, "content": []}},
            ]))
            output = root / "report.json"
            command = [sys.executable, str(SCRIPT), "--from", "2026-10-07", "--to", "2026-10-07", "--codex-home", str(codex), "--claude-home", str(claude), "--json", str(output)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(output.read_text())["skills"], {})
            result = subprocess.run(command + ["--all"], capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(output.read_text())
            self.assertEqual(data["scope"], "all")
            self.assertEqual(data["skills"]["skill-creator"]["uses"], 1)
            self.assertEqual(data["skills"]["skill-creator"]["tokens"], 42)
            self.assertEqual(data["skills"]["documents"]["tokens"], 10)
            self.assertIn("во всех задачах", result.stdout)

    def test_codex_counts_skill_reads_and_labels_total_tokens(self):
        start = 1791378000
        records = [{"timestamp": start, "type": "event_msg",
                    "payload": {"type": "task_started", "turn_id": "turn"}}]

        def call(second, arguments):
            records.append({"timestamp": start + second, "type": "response_item",
                            "payload": {"type": "function_call", "name": "exec_command", "arguments": arguments}})

        def usage(second, input_tokens, cached, output_tokens, total):
            records.append({"timestamp": start + second, "type": "token_usage_record",
                            "payload": {"turn_id": "turn", "response_id": f"response-{second}",
                                        "usage": {"input_tokens": input_tokens, "cached_input_tokens": cached,
                                                  "output_tokens": output_tokens, "total_tokens": total}}})

        call(1, 'cat "/fixture/space project/.agents/skills/absolute-skill/SKILL.md"')
        call(2, "cat .agents/skills/absolute-skill/SKILL.md")
        call(3, "echo cat /fixture/project/.agents/skills/mention/SKILL.md")
        call(4, "cat .agents/skills/absolute-skill/references/SKILL.md")
        usage(5, 30, 10, 12, 42)
        call(6, json.dumps({"cmd": "sed -n '1,30p' .agents/skills/relative-skill/SKILL.md"}))
        usage(7, 7, 4, 3, 10)
        call(8, json.dumps({"cmd": "head -n 20 workdir-skill/SKILL.md",
                            "workdir": "/fixture/project/.agents/skills"}))
        usage(9, 15, 7, 4, 19)
        records.append({"timestamp": start + 11, "type": "turn_context",
                        "payload": {"cwd": "/fixture/project/.agents/skills"}})
        call(12, "cat ./unmeasured-skill/SKILL.md")

        data, markdown = self.run_codex_fixture(start, records)
        observed = {name: (row["uses"], row["tokens"], row["missing_tokens"])
                    for name, row in data["skills"].items()}
        self.assertEqual(observed, {"absolute-skill": (1, 42, 0), "relative-skill": (1, 10, 0),
                                    "workdir-skill": (1, 19, 0), "unmeasured-skill": (1, 0, 1)})
        self.assertEqual(data["coverage"]["Codex turns with skills"], 1)
        self.assertIn("| `relative-skill` | 1 | 1 | 10 |", markdown)
        self.assertIn("| `unmeasured-skill` | 1 | 1 | н/д |", markdown)
        self.assertIn("Токенов всего после активации", markdown)
        self.assertIn("Codex: `total_tokens`", markdown)

    def test_codex_uses_successful_command_events_from_nested_exec(self):
        start = 1791378000
        records = [
            {"timestamp": start, "type": "event_msg", "payload": {"type": "task_started", "turn_id": "turn"}},
            {"timestamp": start + 1, "type": "response_item",
             "payload": {"type": "custom_tool_call", "name": "exec", "input": "await runBatch(commands)"}},
            {"timestamp": start + 2, "type": "response_item",
             "payload": {"type": "function_call", "name": "exec_command",
                         "arguments": "cat .agents/skills/only-requested/SKILL.md"}},
            {"timestamp": start + 5, "type": "token_usage_record",
             "payload": {"turn_id": "turn", "response_id": "response", "usage": {"total_tokens": 23}}},
        ]
        for index, (shell, exit_code) in enumerate([
            ("cat ./nested-read/SKILL.md", 0),
            ("cat ./only-requested/SKILL.md", 1),
            ("echo 'cat ./quoted-example/SKILL.md'", 0),
            ("cat > notes.txt <<'EOF'\ncat ./embedded-example/SKILL.md\nEOF", 0),
        ]):
            records.append({"timestamp": start + 6 + index, "type": "event_msg",
                            "payload": {"type": "item_completed", "turn_id": "turn",
                                        "started_at_ms": (start + 3) * 1000,
                                        "item": {"type": "CommandExecution",
                                                 "command": ["/bin/zsh", "-lc", shell],
                                                 "cwd": "/fixture/project/.agents/skills",
                                                 "exit_code": exit_code}}})

        data, markdown = self.run_codex_fixture(start, records)
        self.assertEqual(set(data["skills"]), {"nested-read"})
        self.assertEqual(data["skills"]["nested-read"]["tokens"], 23)
        self.assertIn("| `nested-read` | 1 | 1 | 23 |", markdown)
