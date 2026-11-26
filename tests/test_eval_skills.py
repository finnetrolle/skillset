"""Exercise the evaluation CLI with a stub at the local HTTP boundary."""
from contextlib import redirect_stdout
from importlib import import_module
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
with patch.object(sys, "path", [str(SCRIPTS), *sys.path]):
    runner = import_module("eval_skills")


class EvaluationCLI(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.case = self.root / "session.md"
        self.case.write_text("Разбери сессию по записи.\n", encoding="utf-8")
        package = self.root / "skills/fixture"
        package.mkdir(parents=True)
        self.instructions = "# Fixture\nUse the supplied evidence.\n"
        (package / "SKILL.md").write_text(self.instructions, encoding="utf-8")
        self.output = self.root / "results"

    def completion(self, *, output_tokens=4, text="Answer", status=200):
        connection = Mock()
        reply = io.BytesIO(json.dumps({
            "model_instance_id": "local-model",
            "output": [{"type": "message", "content": text}],
            "stats": {"input_tokens": 12, "total_output_tokens": output_tokens},
        }).encode())
        reply.status = status
        connection.getresponse.return_value = reply
        return connection

    def run_cli(self, connections, *extra, exit_code=0):
        args = ["--skill", "fixture", "--case", str(self.case), "--model", "local-model",
                "--port", "17123", "--out", str(self.output), "--json", *extra]
        stdout = io.StringIO()
        with (patch.object(runner, "REPO", self.root),
              patch.object(runner, "HTTPConnection", side_effect=connections) as connect,
              redirect_stdout(stdout)):
            self.assertEqual(runner.main(args), exit_code, stdout.getvalue())
        for call in connect.call_args_list:
            self.assertEqual(call.args, ("127.0.0.1", 17123))
        return json.loads(stdout.getvalue()), connect.call_count

    def test_pairs_use_the_same_case_and_model_with_one_skill_injection(self):
        connections = [self.completion(text=f"Answer {index}") for index in range(4)]
        result, count = self.run_cli(connections, "--pairs", "2", "--reasoning", "off")
        self.assertEqual(count, 4)
        report = json.loads(Path(result["results"]).read_text())
        runs = report["runs"]
        order = [run["arm"] for run in runs]
        self.assertEqual(set(order[:2]), {"without_skill", "with_skill"})
        self.assertEqual(order[2:], order[:2][::-1])

        payloads = {}
        for index, (run, connection) in enumerate(zip(runs, connections)):
            method, path, body, _ = connection.request.call_args.args
            self.assertEqual((method, path), ("POST", "/api/v1/chat"))
            payload = json.loads(body)
            self.assertEqual(payload["model"], "local-model")
            self.assertEqual(payload["input"], self.case.read_text())
            self.assertIs(payload["store"], False)
            self.assertEqual(payload["reasoning"], "off")
            self.assertEqual(run["usage"]["total_output_tokens"], 4)
            self.assertEqual((self.output / run["answer"]).read_text(), f"Answer {index}\n")
            if run["arm"] in payloads:
                self.assertEqual(payloads[run["arm"]], payload)
            payloads[run["arm"]] = payload

        baseline = payloads["without_skill"]
        treatment = payloads["with_skill"]
        self.assertNotIn(self.instructions, baseline["system_prompt"])
        self.assertEqual(treatment["system_prompt"],
                         baseline["system_prompt"] + "\n\nApply these skill instructions:\n" + self.instructions)
        self.assertEqual({**treatment, "system_prompt": baseline["system_prompt"]}, baseline)

    def test_truncated_response_cannot_produce_a_complete_comparison(self):
        replies = [self.completion(), self.completion(output_tokens=32)]
        result, count = self.run_cli(replies, "--max-tokens", "32", exit_code=1)
        self.assertEqual(count, 2)
        self.assertIn("generation limit", result["error"])
        self.assertFalse((self.output / "results.json").exists())
        self.assertEqual(len(list(self.output.glob("pair-*.md"))), 1)

    def test_server_redirect_is_rejected_without_following_it(self):
        result, count = self.run_cli([self.completion(status=307)], exit_code=1)
        self.assertEqual(count, 1)
        self.assertIn("HTTP 307", result["error"])
        self.assertFalse((self.output / "results.json").exists())

    def test_timeout_identifies_the_unfinished_answer(self):
        result, count = self.run_cli([TimeoutError()], "--timeout", "3", exit_code=1)
        self.assertEqual(count, 1)
        self.assertIn("pair-01-a.md: local model timed out after 3 seconds", result["error"])
        self.assertFalse((self.output / "results.json").exists())
