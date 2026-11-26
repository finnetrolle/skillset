#!/usr/bin/env python3
"""Capture, seal and verify local solution-council evidence. No code mutations."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROLES = ('architecture', 'development', 'qa')
BUILDER_CHECK = 'reports/builder-check.json'


class Failure(Exception):
    def __init__(self, message, hint='Use a new analysis bundle for changed inputs.', code=1):
        self.hint, self.code = hint, code
        super().__init__(message)


def emit(**values):
    for key, value in values.items():
        if isinstance(value, str):
            quoted = (not value or value != value.strip(' \t') or value in ('true', 'false', 'null')
                      or re.fullmatch(r'[+-]?[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?', value, re.I)
                      or any(c in value for c in ':"\\[]{},') or value.startswith(('-', '#'))
                      or any(ord(c) < 32 for c in value))
            if quoted:
                value = json.dumps(value, ensure_ascii=False).replace('\\b', '\\u0008').replace('\\f', '\\u000c')
        else:
            value = json.dumps(value)
        print(f'{key}: {value}')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(',', ':')).encode()


def read_evidence(path):
    if path.is_symlink():
        raise Failure(f'Symlink evidence is unsupported: {path.name}')
    try:
        contents = path.read_bytes()
        data = json.loads(contents.decode('utf-8'))
    except (OSError, ValueError):
        raise Failure(f'Missing or invalid evidence: {path.name}', 'Read references/packet.md and complete this file.')
    if not isinstance(data, dict):
        raise Failure(f'Expected object: {path.name}')
    return data, contents


def load(path):
    data, _ = read_evidence(path)
    return data


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
        temporary = Path(stream.name)
    temporary.replace(path)


def git(repo, *args):
    p = subprocess.run(['git', '-C', str(repo), *args], capture_output=True,
                       env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
    if p.returncode:
        raise Failure('Repository or named base is unavailable.', 'Check --repo and --base-ref; use snapshot --help.', 2)
    return p.stdout


def root_of(repo):
    return Path(os.fsdecode(git(repo, 'rev-parse', '--show-toplevel')).strip()).resolve()


def snapshot(repo, source, base_ref, exclusions):
    root = root_of(repo)
    relative = Path(source)
    if relative.is_absolute() or '..' in relative.parts or (root / relative).is_symlink():
        raise Failure('Source must be a regular repository-relative file.', 'Pass --source specs/issues/<issue>.md.', 2)
    source_path = root / relative
    if not source_path.is_file():
        raise Failure('Source file is unavailable.', 'Read the current full source before starting analysis.', 2)
    tracked = {os.fsdecode(p) for p in git(root, 'ls-files', '-z').split(b'\0') if p}
    if set(exclusions) & (tracked | {relative.as_posix()}):
        raise Failure('Tracked files or source cannot be excluded.', 'Exclude only known unrelated untracked files.', 2)
    paths = tracked | {os.fsdecode(p) for p in git(root, 'ls-files', '--others', '--exclude-standard', '-z').split(b'\0') if p}
    files = {}
    for name in sorted(paths - set(exclusions)):
        path = root / name
        if path.is_symlink():
            target = path.resolve()
            if not target.is_relative_to(root) or not target.is_file():
                raise Failure(f'Unsupported symlink in snapshot: {name}', 'Provide a checkout with repository-contained file links.', 2)
            files[name] = {'link': os.readlink(path), 'sha256': digest(target.read_bytes())}
        elif path.is_file():
            files[name] = {'sha256': digest(path.read_bytes()), 'executable': bool(path.stat().st_mode & 0o111)}
        elif path.is_dir():
            raise Failure(f'Submodule/directory snapshot unsupported: {name}', 'Capture the dependency separately before using this local gate.', 2)
        else:
            files[name] = {'deleted': True}
    return {'head': os.fsdecode(git(root, 'rev-parse', 'HEAD')).strip(),
            'base_sha': os.fsdecode(git(root, 'rev-parse', '--verify', base_ref + '^{commit}')).strip(),
            'files': files, 'source_sha256': digest(source_path.read_bytes())}


def fresh(repo, inputs):
    observed = snapshot(repo, inputs['source'], inputs['base_ref'], inputs['exclude'])
    if observed != inputs['snapshot']:
        raise Failure('STALE: code, source or base differs from council inputs.')


def text(value):
    return isinstance(value, str) and bool(value.strip())


def strings(value):
    return isinstance(value, list) and bool(value) and all(text(x) for x in value)


def validate(bundle, inputs):
    decision, contents = read_evidence(bundle / 'decision.json')
    status = decision.get('status')
    if status not in ('accepted', 'needs_input', 'blocked'):
        raise Failure('Decision is not final.', 'Complete decision.json as accepted, needs_input or blocked.')
    number = decision.get('round')
    if type(number) is not int or not 0 <= number <= 2:
        raise Failure('Discussion exceeded two rounds.', 'Record the unresolved conflict as blocked/needs_input.')
    if decision.get('inputs_digest') != inputs['digest']:
        raise Failure('Decision belongs to different inputs.')
    paths = ['inputs.json', 'source.md', 'amendments.md']
    current = []
    for round_no in range(number + 1):
        for role in ROLES:
            relative = f'reports/round-{round_no}-{role}.json'
            path = bundle / relative
            if status != 'accepted' and not path.exists():
                continue
            report = load(path)
            if (report.get('role') != role or type(report.get('round')) is not int
                    or report['round'] != round_no or report.get('inputs_digest') != inputs['digest']):
                raise Failure(f'Report has mismatched role/round/snapshot: {relative}')
            if report.get('verdict') not in ('approve', 'concerns', 'blocked'):
                raise Failure(f'Invalid verdict: {relative}')
            if not text(report.get('proposal')) or not strings(report.get('evidence')) or not strings(report.get('risks')):
                raise Failure(f'Incomplete perspective: {relative}', 'Include proposal, code evidence and risks in each report.')
            concerns = report.get('concerns')
            if not isinstance(concerns, list):
                raise Failure(f'Invalid concerns: {relative}')
            identifiers = set()
            for concern in concerns:
                if (not isinstance(concern, dict) or not text(concern.get('id'))
                        or type(concern.get('blocking')) is not bool or not text(concern.get('reason'))
                        or concern['id'] in identifiers):
                    raise Failure(f'Invalid/duplicate concern: {relative}')
                identifiers.add(concern['id'])
            paths.append(relative)
            if round_no == number:
                current.append(report)
    if status == 'accepted':
        for key in ('approach', 'rationale'):
            if not text(decision.get(key)):
                raise Failure(f'Missing decision field: {key}', 'Complete the substantive decision in decision.json.')
        for key in ('alternatives', 'steps', 'requirements', 'tests'):
            if not strings(decision.get(key)):
                raise Failure(f'Missing decision field: {key}', 'Cover requirements, changes and independent test oracles.')
        if decision.get('open_questions') != []:
            raise Failure('Accepted decision has unresolved questions.', 'Resolve them or record needs_input.')
        dispositions = decision.get('dispositions')
        if not isinstance(dispositions, list):
            raise Failure('Decision dispositions are missing.')
        mapped = {}
        for item in dispositions:
            if (not isinstance(item, dict) or item.get('role') not in ROLES or not text(item.get('id'))
                    or item.get('resolution') not in ('resolved', 'accepted_tradeoff', 'unresolved')
                    or not text(item.get('reason'))):
                raise Failure('Invalid concern disposition.')
            key = (item['role'], item['id'])
            if key in mapped:
                raise Failure('Duplicate concern disposition.')
            mapped[key] = item['resolution']
        for report in current:
            if report['verdict'] == 'blocked':
                raise Failure(f'{report["role"]} remains blocked.', 'Resolve the objection and obtain the next round report.')
            for concern in report['concerns']:
                resolution = mapped.get((report['role'], concern['id']))
                allowed = ('resolved',) if concern['blocking'] else ('resolved', 'accepted_tradeoff')
                if resolution not in allowed:
                    raise Failure(f'Unresolved concern: {report["role"]}/{concern["id"]}', 'Resolve blocking concerns before accepting the decision.')
    elif not strings(decision.get('open_questions')):
        raise Failure('Blocked decision must name its questions/blockers.')
    return decision, digest(contents), paths


def builder_check_digest(path, decision_digest):
    review, contents = read_evidence(path)
    hint = 'Review the final decision.json as the implementer and save reports/builder-check.json.'
    if review.get('decision_sha256') != decision_digest:
        raise Failure('Builder check refers to a different decision.', hint)
    findings = review.get('open_findings')
    if not text(review.get('reviewed')) or not isinstance(findings, list) or any(not text(item) for item in findings):
        raise Failure('Incomplete builder check.', 'Record what was reviewed and list any open findings.')
    if findings:
        raise Failure('Builder check has open findings.', 'Resolve the gaps in the plan or acceptance checks, then review it again.')
    return digest(contents)


def package_inputs(bundle):
    data = load(bundle / 'inputs.json')
    if data.get('schema_version') != 1:
        raise Failure('Unsupported analysis packet schema.', 'Create a new bundle with begin.', 2)
    fields = {k: v for k, v in data.items() if k != 'digest'}
    if digest(canonical(fields)) != data.get('digest'):
        raise Failure('Inputs manifest was altered.')
    if digest((bundle / 'source.md').read_bytes()) != data['snapshot']['source_sha256']:
        raise Failure('Preserved source was altered.')
    if digest((bundle / 'amendments.md').read_bytes()) != data['amendments_sha256']:
        raise Failure('Preserved human amendments were altered.')
    return data


def main(args):
    bundle = Path(args.bundle).resolve()
    if args.command == 'begin':
        repo = root_of(args.repo)
        common = Path(os.fsdecode(git(repo, 'rev-parse', '--git-common-dir')).strip())
        common = (repo / common).resolve() if not common.is_absolute() else common.resolve()
        if bundle.is_relative_to(repo) and not bundle.is_relative_to(common):
            raise Failure('Bundle would mutate the code snapshot.', 'Store it outside the working tree or inside canonical Git common-dir.', 2)
        amendment = Path(args.amendments).read_bytes()
        data = {'schema_version': 1, 'source': args.source, 'base_ref': args.base_ref,
                'exclude': sorted(set(args.exclude)), 'execution_mode': args.execution_mode,
                'request_ref': args.request_ref, 'amendments_sha256': digest(amendment),
                'snapshot': snapshot(repo, args.source, args.base_ref, args.exclude)}
        data['digest'] = digest(canonical(data))
        if (bundle / 'inputs.json').exists():
            if package_inputs(bundle) != data:
                raise Failure('Bundle already belongs to other inputs.')
            emit(status='unchanged', bundle=str(bundle), snapshot=data['digest'])
            return
        if bundle.exists() and any(bundle.iterdir()):
            raise Failure('Bundle is not empty.', 'Choose a new evidence directory.', 2)
        bundle.mkdir(parents=True, exist_ok=True)
        (bundle / 'source.md').write_bytes((repo / args.source).read_bytes())
        (bundle / 'amendments.md').write_bytes(amendment)
        write(bundle / 'inputs.json', data)
        write(bundle / 'decision.json', {'status': 'pending', 'round': 0, 'inputs_digest': data['digest']})
        emit(status='pending', bundle=str(bundle), snapshot=data['digest'], next='Collect architecture, development and qa reports on these inputs.')
        return
    inputs = package_inputs(bundle)
    if args.command == 'snapshot':
        fresh(args.repo, inputs)
        emit(status='current', bundle=str(bundle), snapshot=inputs['digest'])
        return
    decision, decision_digest, paths = validate(bundle, inputs)
    hashes = {name: digest((bundle / name).read_bytes()) for name in paths}
    hashes['decision.json'] = decision_digest
    manifest_path = bundle / 'manifest.json'
    if decision['status'] == 'accepted':
        starting = args.command == 'check' and args.mode == 'start'
        sealing_full_cycle = (args.command == 'seal' and inputs['execution_mode'] == 'full_cycle'
                              and not manifest_path.exists())
        builder_check = bundle / BUILDER_CHECK
        if builder_check.exists() or builder_check.is_symlink():
            hashes[BUILDER_CHECK] = builder_check_digest(builder_check, decision_digest)
        elif starting or sealing_full_cycle:
            raise Failure(f'Missing builder check: {BUILDER_CHECK}.',
                          'Review the final decision before sealing. For an already sealed packet, create a new bundle.')
    manifest = {'schema_version': 1, 'status': decision['status'], 'inputs_digest': inputs['digest'], 'files': hashes}
    if args.command == 'seal':
        fresh(args.repo, inputs)
        if manifest_path.exists() or manifest_path.is_symlink():
            if load(manifest_path) != manifest:
                raise Failure('Sealed evidence is immutable.', 'Use a new bundle; preserve this historical decision.')
        else:
            write(manifest_path, manifest)
        emit(status=decision['status'], bundle=str(bundle), snapshot=inputs['digest'], manifest=str(manifest_path))
        return
    if load(manifest_path) != manifest:
        raise Failure('Sealed evidence was altered or is incomplete.', 'Restore immutable evidence or create a new bundle.')
    if decision['status'] != 'accepted':
        raise Failure(f'Analysis is {decision["status"]}.', 'Resolve the recorded question/blocker before implementation.')
    if args.mode == 'start':
        if not args.repo:
            raise Failure('--repo is required for start gate.', 'Use check --repo <checkout> --bundle <packet> --mode start.', 2)
        fresh(args.repo, inputs)
    emit(status='accepted', mode=args.mode, bundle=str(bundle), snapshot=inputs['digest'], manifest=str(manifest_path))


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kwargs):
        kwargs['allow_abbrev'] = False
        super().__init__(*args, **kwargs)

    def error(self, message):
        flags = ', '.join(x for a in self._actions for x in a.option_strings)
        raise Failure(message, f'{self.prog} valid flags: {flags}; read {self.prog} --help.', 2)


def parser():
    p = Parser(description='Capture, seal and verify solution-council evidence; code/source remain read-only.',
               epilog='Examples: council.py begin --help; council.py check --bundle <packet> --mode integrity')
    sub = p.add_subparsers(dest='command', required=True, parser_class=Parser)
    examples = {
        'begin': 'Examples:\n  council.py begin --repo . --source issue.md --base-ref origin/main --bundle <packet> --execution-mode analysis_only --request-ref <human> --amendments <file>\n  council.py begin --repo <issue-checkout> --source issue.md --base-ref origin/main --bundle <new-packet> --execution-mode full_cycle --request-ref <human> --amendments <file> --exclude .DS_Store',
        'snapshot': 'Examples:\n  council.py snapshot --repo . --bundle <packet>\n  council.py snapshot --repo <issue-checkout> --bundle <packet>',
        'seal': 'Examples:\n  council.py seal --repo . --bundle <packet>\n  council.py seal --repo <issue-checkout> --bundle <packet>',
        'check': 'Examples:\n  council.py check --repo <issue-checkout> --bundle <packet> --mode start\n  council.py check --bundle <packet> --mode integrity',
    }
    for name in ('begin', 'snapshot', 'seal', 'check'):
        c = sub.add_parser(name, description={'begin':'Capture source and current code/base inputs.', 'snapshot':'Confirm current inputs before and after a council report.', 'seal':'Preserve a final decision, perspectives and the builder check for a new full cycle.', 'check':'Verify accepted evidence; start also requires a builder check and current code/source/base.'}[name],
                           epilog=examples[name], formatter_class=argparse.RawDescriptionHelpFormatter)
        c.add_argument('--bundle', required=True, help='Absolute persistent evidence directory')
        c.add_argument('--repo', required=name != 'check', help='Current repository checkout; required for check --mode start')
        if name == 'begin':
            c.add_argument('--source', required=True, help='Repository-relative full source issue path')
            c.add_argument('--base-ref', required=True, help='Explicit named comparison base')
            c.add_argument('--execution-mode', choices=('analysis_only', 'full_cycle'), required=True)
            c.add_argument('--request-ref', required=True, help='Original human request reference; grants no new authorization')
            c.add_argument('--amendments', required=True, help='UTF-8 file containing exact human amendments, or explicit none')
            c.add_argument('--exclude', action='append', default=[], help='Exact unrelated untracked file to exclude; repeatable')
        if name == 'check':
            c.add_argument('--mode', choices=('start', 'integrity'), default='start', help='Fresh start or historical integrity; default: start')
    return p


if __name__ == '__main__':
    try:
        if len(sys.argv) == 1:
            emit(bin=str(Path(__file__).resolve()), description='Capture, seal and verify solution-council evidence.', bundles=0,
                 next='No bundle selected. Use begin --help or check --help.')
        else:
            main(parser().parse_args())
    except Failure as error:
        emit(status='blocked', error=str(error), help=error.hint)
        sys.exit(error.code)
    except (OSError, KeyError, TypeError, ValueError):
        emit(status='blocked', error='Invalid or unavailable packet input.', help='Read references/packet.md and restore the input file.')
        sys.exit(2)
