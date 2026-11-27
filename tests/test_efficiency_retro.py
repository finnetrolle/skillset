import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "skills" / "efficiency-retro" / "scripts" / "report.py"
ROOT = "01234567-aaaa-bbbb-cccc-000000000001"
CHILD = "01234567-aaaa-bbbb-cccc-000000000002"
OTHER = "01234567-aaaa-bbbb-cccc-000000000003"


def iso(sec):
    return dt.datetime.fromtimestamp(1767225600 + sec, dt.timezone.utc).isoformat()


def event(sec, event_type, **payload):
    return {"timestamp": iso(sec), "type": event_type, "payload": payload}


def begin(sec, ident, root=None):
    return event(sec, "event_msg", type="task_started", turn_id=ident, root_turn_id=root or ident,
                 started_at=1767225600 + sec, model_context_window=1000)


def end(sec, ident):
    return event(sec, "event_msg", type="task_complete", turn_id=ident, duration_ms=9000)


def usage(sec, turn, response, inputs, cached, outputs):
    fields = dict(input_tokens=inputs, cached_input_tokens=cached, output_tokens=outputs,
                  total_tokens=inputs + outputs, reasoning_output_tokens=1)
    return event(sec, "token_usage_record", turn_id=turn, response_id=response, usage=fields)


class EfficiencyRetroCLI(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.home = Path(self.directory.name)
        self.sessions = self.home / "sessions"
        self.sessions.mkdir()
        self.repo = self.home / "project"
        self.repo.mkdir()
        (self.repo / ".git").mkdir()
        self.output = self.home / "report.json"

    def write(self, ident, events, *, at=0, parent=None, repo=None, role=None):
        path = self.sessions / f"rollout-{ident}.jsonl"
        head = event(at, "session_meta", id=ident, cwd=str(repo or self.repo),
                     parent_thread_id=parent, agent_path=role, source="subagent" if parent else "vscode")
        path.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in [head, *events]))
        return path

    def run_report(self, *args):
        result = subprocess.run(
            [sys.executable, str(CLI), "--codex-home", str(self.home), "--output", str(self.output), *args],
            cwd=self.repo, text=True, capture_output=True, check=False, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(self.output.read_text())

    def test_nested_agents_cache_context_and_no_double_count(self):
        self.write(ROOT, [
            begin(0, "root"),
            event(0, "response_item", type="message", role="user", content="$ralph-epic 3 private-canary"),
            usage(2, "root", "a", 300, 100, 10),
            usage(2, "root", "a", 300, 100, 10),
            usage(6, "root", "b", 400, 300, 20),
            event(6, "response_item", type="compaction"),
            event(6, "compacted"),
            event(7, "event_msg", type="error", codex_error_info="ContextWindowExceeded"),
            end(10, "root"),
        ])
        self.write(CHILD, [
            begin(0, "replayed"),
            usage(3, "replayed", "inherited", 900, 0, 100),
            begin(3, "child", "root"),
            usage(4, "child", "c", 950, 900, 50),
            end(9, "child"),
        ], at=3, parent=ROOT, role="/root/implement_03_01")
        r = self.run_report("--session", ROOT, "--session", CHILD, "--epic", "3")
        all_data = r["overall"]
        self.assertEqual((all_data["requests"], all_data["total_tokens"]), (3, 1730))
        self.assertEqual(all_data["cache_hit_pct"], 78.79)
        self.assertEqual(all_data["context"]["peak_pct"], 95)
        self.assertEqual(all_data["compactions_observed"], 1)
        self.assertEqual(all_data["overflows_observed"], 1)
        self.assertEqual(all_data["active_wall_seconds"], 10)
        self.assertEqual(all_data["sum_agent_active_seconds"], 16)
        self.assertEqual({row["key"][-1] for row in r["by_issue"]}, {"без карточки", "3.1"})
        self.assertNotIn("private-canary", self.output.read_text())
        mine = self.run_report("--session", CHILD)
        self.assertEqual(mine["overall"]["total_tokens"], 1000)

    def test_half_open_period_labels_and_legacy_counter(self):
        old = {"last_token_usage": {"input_tokens": 17, "cached_input_tokens": 7, "output_tokens": 3},
               "total_token_usage": {"total_tokens": 20}, "model_context_window": 100}
        self.write(ROOT, [
            begin(0, "root"),
            event(1, "event_msg", type="token_count", info=old),
            event(1.1, "event_msg", type="token_count", info=old),
            event(3, "event_msg", type="token_count", info={**old, "total_token_usage": {"total_tokens": 40}}),
            end(4, "root"),
        ])
        labels = self.home / "labels.json"
        labels.write_text(json.dumps([dict(session=ROOT, **{"from": iso(0), "to": iso(4)}, issue="03.7")]))
        r = self.run_report("--session", ROOT[:8] + "-aaaa-bbbb-cccc-000000000001", "--issue", "3.7",
                            "--labels", str(labels), "--from", iso(0), "--to", iso(3))
        self.assertEqual(r["overall"]["total_tokens"], 20)
        self.assertEqual(r["overall"]["turns_with_current_usage_format"], 0)
        self.assertEqual(r["overall"]["active_wall_seconds"], 3)

    def test_timing_and_runner_attempts_exclude_reused_stage(self):
        def item(start, stop, ident, kind, **data):
            return event(stop, "event_msg", type="item_completed", turn_id="root",
                         started_at_ms=(1767225600 + start) * 1000,
                         completed_at_ms=(1767225600 + stop) * 1000,
                         item={"type": kind, "id": ident, **data})

        self.write(ROOT, [
            begin(0, "root"),
            event(0, "response_item", type="message", role="user", content="Выполни issue 03.1"),
            item(0, 2, "one", "Reasoning"),
            item(2, 4, "two", "CollabAgentToolCall"),
            item(3, 5, "three", "CommandExecution", command="bash scripts/pipeline-sonar", exit_code=1),
            item(5, 6, "four", "CommandExecution", command="bash scripts/pipeline-sonar", exit_code=0),
            end(10, "root"),
        ])
        stages = []
        for start, stop, code in [(3, 5, 1), (5, 6, 0)]:
            stages.append(dict(gate="sonar", startedAt=iso(start), finishedAt=iso(stop), exitCode=code, durationMs=1000))
        for run, s in enumerate([stages[:1], [dict(stages[0], reusedFrom="older"), stages[1]]]):
            path = self.repo / ".acceptance-evidence" / str(run) / "manifest.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"config": {"source": "specs/issues/issue-03-01-some-test.md"},
                                        "startedAt": iso(3 + run * 2), "stages": s}))
        r = self.run_report("--session", ROOT)
        self.assertEqual(r["overall"]["ai_observed_wall_seconds"], 2)
        self.assertEqual(r["overall"]["harness_observed_wall_seconds"], 2)
        self.assertEqual(r["overall"]["tools_observed_wall_seconds"], 3)
        self.assertEqual(r["overall"]["observed_categories_overlap_seconds"], 1)
        self.assertEqual(r["overall"]["unclassified_active_seconds"], 4)
        self.assertEqual(r["overall"]["repeated_exact_commands_by_family"], {"pipeline-sonar": 1})
        self.assertEqual(r["external"]["by_gate"][0]["attempts"], 2)
        self.assertEqual(r["external"]["by_gate"][0]["nonzero_exits"], 1)
        self.assertEqual(len(r["external"]["reused_stages"]), 1)
        self.assertIsNone(r["overall"]["total_tokens"])

    def test_exact_epic_selector_keeps_numbered_follow_up_separate(self):
        for ident, issue in ((ROOT, "02.1"), (OTHER, "02.1.1")):
            self.write(ident, [
                begin(0, ident),
                event(0, "response_item", type="message", role="user", content="issue " + issue),
                usage(5, ident, "r", 20, 10, 5),
                end(10, ident),
            ])
        parent = self.run_report("--repo", str(self.repo), "--epic", "2")
        self.assertEqual([r["key"][-1] for r in parent["by_issue"]], ["2.1"])
        child = self.run_report("--repo", str(self.repo), "--epic", "2.1")
        self.assertEqual([r["key"][-1] for r in child["by_issue"]], ["2.1.1"])

    def test_epic_orchestrator_does_not_inherit_first_check_run_card(self):
        self.write(ROOT, [
            begin(0, "r"),
            event(0, "response_item", type="message", role="user", content="$ralph-epic 2.1"),
            event(1, "event_msg", type="item_completed", turn_id="r",
                  item={"type":"CommandExecution", "id":"cmd", "command":
                        "scripts/check-run run --source specs/issues/issue-02-1-01-family.md"}),
            usage(2, "r", "r", 9, 0, 1),
            end(10, "r"),
        ])
        cards = self.repo / "specs/issues"
        cards.mkdir(parents=True)
        (cards/"issue-02-1-02-family.md").touch()
        self.write(CHILD, [begin(3, "c", "r"), usage(4, "c", "c", 9, 0, 1), end(8, "c")],
                   at=3, parent=ROOT, role="/root/impl_0212")
        r = self.run_report("--session", ROOT, "--epic", "2.1")
        self.assertEqual({row["key"][-1] for row in r["by_issue"]}, {"без карточки", "2.1.2"})

    def test_date_range_across_projects_keeps_issue_dimensions_separate(self):
        peer = self.home / "peer"
        peer.mkdir()
        (peer / ".git").mkdir()
        for ident, repo in ((ROOT, self.repo), (OTHER, peer)):
            self.write(ident, [
                begin(0, ident),
                event(0, "response_item", type="message", role="user", content="issue 04.1"),
                usage(5, ident, "r", 20, 10, 5),
                end(10, ident),
            ], repo=repo)
        r = self.run_report("--from", "2026-01-01", "--to", "2026-01-01", "--timezone", "UTC")
        self.assertEqual(r["overall"]["total_tokens"], 50)
        self.assertEqual(len(r["by_issue"]), 2)
        self.assertEqual(len(r["by_session"]), 2)


if __name__ == "__main__":
    unittest.main()
