"""Observable council CLI invariants in isolated repositories, never home skills."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import shutil

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/solution-council/scripts/council.py'


class CouncilCliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root / 'repo'
        self.repo.mkdir()
        self.git('init', '-q', '-b', 'main')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'fixture@example.invalid')
        (self.repo / 'issue.md').write_text('# TNG-99\n- **Статус:** Ready for implementation\nReturn hello.\n')
        (self.repo / 'code.py').write_text('def hello():\n    return "hello"\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.amendments = self.root / 'amendments.md'
        self.amendments.write_text('No human amendments.\n')
        self.bundle = self.root / 'bundle'
        self.begin()

    def git(self, *args):
        return subprocess.run(['git', '-C', str(self.repo), *args], capture_output=True, text=True, check=True).stdout

    def cli(self, *args, expected=0):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        self.assertEqual(result.stderr, '', result.stderr)
        return result.stdout

    def begin(self, *extra, expected=0, execution_mode='full_cycle'):
        return self.cli('begin', '--repo', str(self.repo), '--source', 'issue.md', '--base-ref', 'origin/main',
                        '--bundle', str(self.bundle), '--execution-mode', execution_mode, '--request-ref', 'human-fixture-1',
                        '--amendments', str(self.amendments), *extra, expected=expected)

    def decision(self, status='accepted', number=0, *, builder_checked=True):
        inputs = json.loads((self.bundle / 'inputs.json').read_text())
        for round_no in range(number + 1):
            for role in ('architecture', 'development', 'qa'):
                path = self.bundle / f'reports/round-{round_no}-{role}.json'
                path.parent.mkdir(exist_ok=True)
                path.write_text(json.dumps({'role':role, 'round':round_no, 'inputs_digest':inputs['digest'],
                    'verdict':'approve','proposal':'Use current hello function.','evidence':['code.py:1 returns hello.'],
                    'risks':['No new public seam.'],'concerns':[]}))
        decision = {'status':status,'round':number,'inputs_digest':inputs['digest'],
            'approach':'Reuse hello','rationale':'Requirement already matches seam',
            'alternatives':['New class rejected: no new responsibility.'],
            'steps':['Check hello in code.py against source.'],
            'requirements':['Return hello: code.py and exact output assertion.'],
            'tests':['Call hello; exact literal hello is independent expected result.'],
            'dispositions':[],'open_questions':[] if status=='accepted' else ['Required oracle not available.']}
        (self.bundle / 'decision.json').write_text(json.dumps(decision))
        if status == 'accepted' and builder_checked:
            self.builder_check()

    def builder_check(self, *open_findings):
        decision = (self.bundle / 'decision.json').read_bytes()
        review = {
            'decision_sha256': hashlib.sha256(decision).hexdigest(),
            'reviewed': 'Followed steps through code.py; verified the public return value and the exact test oracle.',
            'open_findings': list(open_findings),
        }
        (self.bundle / 'reports/builder-check.json').write_text(json.dumps(review))

    def seal(self, expected=0):
        return self.cli('seal','--repo',str(self.repo),'--bundle',str(self.bundle), expected=expected)

    def check(self, mode='start', expected=0):
        return self.cli('check','--repo',str(self.repo),'--bundle',str(self.bundle),'--mode',mode, expected=expected)

    def edit_json(self, relative, mutate):
        path = self.bundle / relative
        data = json.loads(path.read_text())
        mutate(data)
        path.write_text(json.dumps(data))

    def test_accepted_start_and_idempotent_capture_seal(self):
        saved = (self.bundle / 'inputs.json').read_bytes()
        self.begin()
        self.assertEqual(saved, (self.bundle / 'inputs.json').read_bytes())
        self.decision()
        self.seal()
        manifest = (self.bundle / 'manifest.json').read_bytes()
        self.seal()
        self.assertEqual(manifest, (self.bundle / 'manifest.json').read_bytes())
        self.check()
        self.assertEqual(self.git('status','--porcelain'), '')

    def test_missing_perspective_prevents_acceptance(self):
        self.decision()
        (self.bundle / 'reports/round-0-qa.json').unlink()
        self.seal(expected=1)
        self.assertFalse((self.bundle / 'manifest.json').exists())

    def test_builder_check_blocks_unreviewed_and_open_full_cycle_plans(self):
        self.decision(builder_checked=False)
        self.assertIn('builder-check.json', self.seal(expected=1))
        self.assertFalse((self.bundle / 'manifest.json').exists())

        self.builder_check('Empty input is reachable in code.py; source and test plan give no expected result.')
        self.assertIn('open findings', self.seal(expected=1))
        self.assertFalse((self.bundle / 'manifest.json').exists())

        self.edit_json('decision.json', lambda plan: plan['tests'].append('Empty input returns the empty string.'))
        self.builder_check()
        self.seal()
        self.check()

    def test_builder_check_binds_the_final_plan_and_is_sealed(self):
        self.decision()
        self.edit_json('decision.json', lambda plan: plan['steps'].append('Handle an empty input before formatting.'))
        self.assertIn('different decision', self.seal(expected=1))
        self.builder_check()
        self.seal()
        self.check()

        self.edit_json('reports/builder-check.json', lambda report: report.update(reviewed='Replaced reviewer notes.'))
        self.assertIn('altered or is incomplete', self.check('integrity', expected=1))

    def test_analysis_only_can_finish_without_a_builder_check_but_cannot_start(self):
        self.bundle = self.root / 'analysis-only'
        self.begin(execution_mode='analysis_only')
        self.decision(builder_checked=False)
        self.seal()
        self.check('integrity')
        self.assertIn('builder-check.json', self.check(expected=1))

    def test_legacy_full_cycle_packet_keeps_integrity_and_cannot_start(self):
        self.decision(builder_checked=False)
        inputs = json.loads((self.bundle / 'inputs.json').read_text())
        files = ['inputs.json', 'source.md', 'amendments.md', 'decision.json',
                 'reports/round-0-architecture.json', 'reports/round-0-development.json', 'reports/round-0-qa.json']
        record = {'schema_version': 1, 'status': 'accepted', 'inputs_digest': inputs['digest'],
                  'files': {name: hashlib.sha256((self.bundle / name).read_bytes()).hexdigest() for name in files}}
        manifest = self.bundle / 'manifest.json'
        manifest.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n')
        original = manifest.read_bytes()
        self.check('integrity')
        self.seal()
        self.assertEqual(manifest.read_bytes(), original)
        output = self.check(expected=1)
        self.assertIn('builder-check.json', output)
        self.assertIn('create a new bundle', output)

    def test_blocking_concern_cannot_be_voted_away(self):
        self.decision()
        self.edit_json('reports/round-0-qa.json', lambda x:x.update(verdict='concerns', concerns=[{'id':'Q1','blocking':True,'reason':'No observable result.'}]))
        self.edit_json('decision.json', lambda x:x.update(dispositions=[{'role':'qa','id':'Q1','resolution':'accepted_tradeoff','reason':'Two other roles approve.'}]))
        self.seal(expected=1)

    def test_nonblocking_tradeoff_has_recorded_disposition(self):
        self.decision()
        self.edit_json('reports/round-0-architecture.json', lambda x:x.update(verdict='concerns', concerns=[{'id':'A1','blocking':False,'reason':'Alternative has different maintenance cost.'}]))
        self.edit_json('decision.json', lambda x:x.update(dispositions=[{'role':'architecture','id':'A1','resolution':'accepted_tradeoff','reason':'Current implementation has fewer responsibilities.'}]))
        self.builder_check()
        self.seal()
        self.check()

    def test_unknown_test_plan_never_accepts(self):
        self.decision()
        self.edit_json('decision.json', lambda x:x.update(tests=[]))
        self.seal(expected=1)

    def test_changed_source_or_code_blocks_start_but_preserves_history(self):
        self.decision(); self.seal()
        manifest = (self.bundle / 'manifest.json').read_bytes()
        (self.repo / 'code.py').write_text('def hello():\n    return "other"\n')
        self.check(expected=1)
        self.check(mode='integrity')
        self.assertEqual(manifest, (self.bundle / 'manifest.json').read_bytes())
        self.git('checkout','--','code.py')
        (self.repo / 'issue.md').write_text('Changed requirement\n')
        self.check(expected=1)

    def test_base_advance_blocks_old_analysis(self):
        self.decision(); self.seal()
        tree = self.git('rev-parse','HEAD^{tree}').strip()
        parent = self.git('rev-parse','HEAD').strip()
        commit = subprocess.run(['git','-C',str(self.repo),'commit-tree',tree,'-p',parent],input='Concurrent base\n',capture_output=True,text=True,check=True).stdout.strip()
        self.git('update-ref','refs/remotes/origin/main',commit)
        self.check(expected=1)

    def test_new_amendments_need_new_bundle(self):
        self.amendments.write_text('Human changes public contract.\n')
        self.begin(expected=1)
        self.assertEqual((self.bundle/'amendments.md').read_text(),'No human amendments.\n')

    def test_new_worktree_must_preserve_analyzed_source(self):
        source=self.repo/'issue.md'
        source.write_text(source.read_text()+'Approved additional requirement.\n')
        self.bundle=self.root/'source-v2-bundle'
        self.begin(); self.decision(); self.seal()
        checkout=self.root/'implementation'
        self.git('worktree','add','--detach',str(checkout),'HEAD')
        self.cli('check','--repo',str(checkout),'--bundle',str(self.bundle),'--mode','start',expected=1)
        shutil.copy2(source,checkout/'issue.md')
        self.cli('check','--repo',str(checkout),'--bundle',str(self.bundle),'--mode','start')
        self.assertEqual((checkout/'issue.md').read_bytes(),source.read_bytes())

    def test_report_and_decision_tampering_block_integrity(self):
        self.decision(); self.seal()
        self.edit_json('reports/round-0-qa.json',lambda x:x.update(proposal='Different plan'))
        self.check('integrity',expected=1)
        self.seal(expected=1)

    def test_blocked_and_needs_input_are_not_start_gates(self):
        for status in ('blocked','needs_input'):
            with self.subTest(status=status):
                (self.bundle/'manifest.json').unlink(missing_ok=True)
                self.decision(status=status)
                self.seal()
                self.check(expected=1)

    def test_two_round_limit_and_snapshot_disagreement(self):
        self.decision(number=2)
        self.seal(); self.check()
        self.edit_json('decision.json',lambda x:x.update(round=3))
        self.seal(expected=1)
        self.decision()
        self.edit_json('reports/round-0-qa.json',lambda x:x.update(inputs_digest='other'))
        self.seal(expected=1)

    def test_in_tree_bundle_and_tracked_exclusion_rejected(self):
        old=self.bundle
        self.bundle=self.repo/'analysis'
        self.begin(expected=2)
        self.assertFalse(self.bundle.exists())
        self.bundle=self.root/'new-bundle'
        self.begin('--exclude','code.py',expected=2)
        self.assertFalse(self.bundle.exists())
        self.bundle=old

    def test_unknown_flags_and_home_are_structured_without_mutations(self):
        before=(self.bundle/'inputs.json').read_bytes()
        self.cli('check','--bundle',str(self.bundle),'--mod','start',expected=2)
        self.assertEqual(before,(self.bundle/'inputs.json').read_bytes())
        self.cli()


if __name__ == '__main__':
    unittest.main()
