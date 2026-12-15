#!/usr/bin/env python3
"""Offline unit tests for scripts/ci/nightly_triage.py.

No network and no subprocess: every external command is served by FakeRunner
from fixture JSON, so the suite runs on any host.
"""

import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('nightly_triage',
                                              ROOT / 'scripts/ci/nightly_triage.py')
triage_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(triage_module)

RUN_ID = 47000000001
RUN_URL = 'https://github.com/Poryadok/VoiceRoot/actions/runs/%d' % RUN_ID

QUARANTINE = {
    'schema': 'voice-ci-quarantine-v1',
    'entries': [
        {'job': 'local-ci-parity', 'reason': 'structural timeout', 'task': 'CI-PARITY',
         'since': '2026-12-04'},
        {'job': 'space-native-installer-integration', 'reason': 'band-borderline flake',
         'task': 'SPACE-BAN-LEASE-BUDGET', 'since': '2026-12-04'},
    ],
}

JOBS = [
    {'name': 'changes', 'conclusion': 'success', 'databaseId': 1, 'url': RUN_URL + '/job/1',
     'steps': []},
    {'name': 'ci-gate', 'conclusion': 'skipped', 'databaseId': 2, 'url': RUN_URL + '/job/2',
     'steps': []},
    {'name': 'voice-history-audit', 'conclusion': 'failure', 'databaseId': 3,
     'url': RUN_URL + '/job/3',
     'steps': [{'name': 'Full historical provenance', 'conclusion': 'failure'}]},
    {'name': 'local-ci-parity', 'conclusion': 'cancelled', 'databaseId': 4,
     'url': RUN_URL + '/job/4', 'steps': []},
    {'name': 'space-native-installer-integration', 'conclusion': 'skipped', 'databaseId': 5,
     'url': RUN_URL + '/job/5', 'steps': []},
    {'name': 'backend-go (role)', 'conclusion': 'failure', 'databaseId': 6,
     'url': RUN_URL + '/job/6',
     'steps': [{'name': 'Go tests', 'conclusion': 'failure'}]},
    {'name': 'compose-e2e', 'conclusion': 'timed_out', 'databaseId': 7, 'url': RUN_URL + '/job/7',
     'steps': []},
    {'name': 'odd-job', 'conclusion': 'neutral', 'databaseId': 8, 'url': RUN_URL + '/job/8',
     'steps': []},
]

RESIDUAL_LOG = [
    'voice-history-audit\tUNKNOWN STEP\t2026-12-04T02:40:12Z NATIVE-P3 source rejected: '
    'bridge_master_event',
    'voice-history-audit\tUNKNOWN STEP\t2026-12-04T02:40:12Z F13 collector failure: '
    'category=unknown base_origin=fallback',
    'voice-history-audit\tUNKNOWN STEP\t2026-12-04T02:40:12Z ##[error]Process completed with '
    'exit code 1.',
]

PLAIN_LOG = [
    'backend-go (role)\tGo tests\t2026-12-04T02:40:12Z --- FAIL: TestRoleBan',
    'backend-go (role)\tGo tests\t2026-12-04T02:40:12Z ##[error]Process completed with exit code 1.',
]


class FakeRunner:
    """Serves gh/tt command output from fixtures and records every argv."""

    def __init__(self, jobs=None, logs=None, searches=None, failures=None):
        self.jobs = JOBS if jobs is None else jobs
        self.logs = logs or {}
        self.searches = searches or {}
        self.failures = failures or {}
        self.calls = []
        self.writes = []

    def _fail(self, key):
        if key in self.failures:
            raise triage_module.CommandError(self.failures[key])

    def json(self, argv, timeout=90):
        self.calls.append(list(argv))
        if 'list' in argv:
            self._fail('list')
            return [{'databaseId': RUN_ID, 'createdAt': '2026-12-04T02:35:38Z',
                     'conclusion': 'failure'}]
        if 'view' in argv:
            self._fail('view')
            return {'databaseId': RUN_ID, 'url': RUN_URL, 'conclusion': 'failure',
                    'createdAt': '2026-12-04T02:35:38Z', 'status': 'completed',
                    'event': 'schedule', 'headBranch': 'master', 'jobs': self.jobs}
        if 'search' in argv:
            job = argv[argv.index('search') + 1]
            self._fail('search:' + job)
            return {'items': self.searches.get(job, []), 'limit': 10, 'total': 0}
        raise AssertionError('unexpected json command: %r' % (argv,))

    def text(self, argv, timeout=90):
        self.calls.append(list(argv))
        if 'comment' in argv:
            self._fail('comment')
            self.writes.append(('comment', argv[argv.index('comment') + 1]))
            return '{}'
        if 'create' in argv:
            self._fail('create')
            self.writes.append(('create', argv[argv.index('create') + 1]))
            return '{}'
        raise AssertionError('unexpected text command: %r' % (argv,))

    def log(self, argv, signatures=(), timeout=300):
        self.calls.append(list(argv))
        job_id = argv[argv.index('--job') + 1]
        self._fail('log:' + str(job_id))
        lines = self.logs.get(str(job_id), PLAIN_LOG)
        matched, hits = set(), []
        for key, needle in signatures:
            for line in lines:
                if needle in line:
                    matched.add(key)
                    hits.append(line)
        kept = [line for line in lines if not triage_module.NOISE_RE.search(line)]
        signal = [line for line in kept if triage_module.SIGNAL_RE.search(line)]
        strong = [line for line in kept if triage_module.STRONG_RE.search(line)]
        return triage_module.LogCapture(True, tail=kept[-5:], signal=signal, strong=strong,
                                        hits=hits, matched=matched, lines=len(lines))


def options(**overrides):
    base = {'dry_run': False, 'run_id': None, 'quarantine': None,
            'tt_url': 'http://tt.invalid', 'tt_project': 'voice',
            'tt_cmd': ['tt'], 'gh_cmd': ['gh']}
    base.update(overrides)
    return SimpleNamespace(**base)


def run_triage(runner=None, registry=QUARANTINE, path=None, **overrides):
    runner = runner or FakeRunner(logs={'3': RESIDUAL_LOG})
    opts = options(**overrides)
    if path is not None:
        opts.quarantine = path
    else:
        handle = tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8')
        json.dump(registry, handle)
        handle.close()
        opts.quarantine = handle.name
    report, write_failed = triage_module.triage(opts, runner)
    return report, write_failed, runner


class ClassificationTests(unittest.TestCase):
    def test_classification_maps_known_conclusions(self):
        self.assertEqual(triage_module.classify({'conclusion': 'success'}), 'success')
        self.assertEqual(triage_module.classify({'conclusion': 'timed_out'}), 'timed_out')
        self.assertEqual(triage_module.classify({'conclusion': 'neutral'}), 'other')
        self.assertEqual(triage_module.classify({}), 'other')

    def test_summary_counts_every_classification(self):
        report, _, _ = run_triage()
        self.assertIn('| success | 1 |', report)
        self.assertIn('| skipped | 2 |', report)
        self.assertIn('| failure | 2 |', report)
        self.assertIn('| cancelled | 1 |', report)
        self.assertIn('| timed_out | 1 |', report)
        self.assertIn('| other | 1 |', report)
        self.assertIn('## Reds and actions taken', report)
        self.assertIn('## Quarantined, not validated', report)
        self.assertIn('## Known residuals (annotated, no task)', report)
        self.assertIn('## Data gaps', report)

    def test_unclassified_conclusion_is_a_data_gap(self):
        report, _, _ = run_triage()
        self.assertIn('job `odd-job` has unclassified conclusion `neutral`', report)


class QuarantineTests(unittest.TestCase):
    def test_quarantined_jobs_are_never_red(self):
        report, _, runner = run_triage()
        self.assertIn('| local-ci-parity | cancelled | CI-PARITY |', report)
        self.assertIn('| space-native-installer-integration | skipped | SPACE-BAN-LEASE-BUDGET |',
                      report)
        self.assertNotIn('nightly: local-ci-parity red', report)
        self.assertNotIn('nightly: space-native-installer-integration red', report)
        written = {code for _, code in runner.writes}
        self.assertNotIn('CI-NIGHTLY-LOCAL-CI-PARITY', written)
        self.assertNotIn('CI-NIGHTLY-SPACE-NATIVE-INSTALLER-INTEGRATION', written)

    def test_quarantined_non_skip_conclusion_is_flagged(self):
        report, _, _ = run_triage()
        self.assertIn('quarantined job `local-ci-parity` concluded `cancelled` instead of skipped',
                      report)

    def test_foreign_quarantine_schema_keeps_jobs_visible(self):
        report, _, runner = run_triage(registry={'schema': 'other-v9', 'entries': []})
        self.assertIn('quarantine registry schema is not voice-ci-quarantine-v1', report)
        self.assertIn('CI-NIGHTLY-LOCAL-CI-PARITY', report)
        self.assertTrue(runner.writes)

    def test_missing_quarantine_file_is_a_data_gap(self):
        missing = Path(tempfile.gettempdir()) / 'voice-nightly-triage-missing-quarantine.json'
        self.assertFalse(missing.exists())
        report, _, _ = run_triage(path=str(missing))
        self.assertIn('quarantine registry unreadable', report)
        self.assertIn('CI-NIGHTLY-LOCAL-CI-PARITY', report)


class ResidualTests(unittest.TestCase):
    def test_known_residual_is_annotated_without_any_task(self):
        report, write_failed, runner = run_triage()
        self.assertIn('| voice-history-audit | failure | CI-HISTORY |', report)
        self.assertIn('no task was created or commented for this job.', report)
        self.assertNotIn('CI-NIGHTLY-VOICE-HISTORY-AUDIT', report)
        self.assertFalse([write for write in runner.writes
                          if 'VOICE-HISTORY-AUDIT' in write[1]])
        self.assertFalse(write_failed)

    def test_residual_name_without_signature_stays_a_red(self):
        runner = FakeRunner(logs={'3': PLAIN_LOG})
        report, _, runner = run_triage(runner=runner)
        self.assertIn('matches known residual `CI-HISTORY` by name but no registered signature',
                      report)
        self.assertIn('CI-NIGHTLY-VOICE-HISTORY-AUDIT', report)

    def test_unreadable_residual_log_never_spawns_a_task(self):
        runner = FakeRunner(logs={'3': RESIDUAL_LOG},
                            failures={'log:3': 'TLS handshake timeout'})
        report, write_failed, runner = run_triage(runner=runner)
        self.assertIn('## Known residuals, signature unverified (no task)', report)
        self.assertIn('| voice-history-audit | failure | CI-HISTORY |', report)
        self.assertIn('no task was created and a human must confirm the signature', report)
        self.assertFalse([write for write in runner.writes if 'VOICE-HISTORY-AUDIT' in write[1]])
        self.assertNotIn('CI-NIGHTLY-VOICE-HISTORY-AUDIT', report)
        self.assertFalse(write_failed)

    def test_residual_table_is_extensible(self):
        self.assertTrue(all({'job', 'signatures', 'reference', 'note'} <= set(entry)
                            for entry in triage_module.KNOWN_RESIDUALS))

    def test_residual_excerpt_drops_branch_noise(self):
        noisy = ['voice-history-audit\tUNKNOWN STEP\t2026-12-04T02:35:48Z  * [new branch]   '
                 'codex/ci-failure-x -> origin/codex/ci-failure-x'] + RESIDUAL_LOG
        report, _, _ = run_triage(runner=FakeRunner(logs={'3': noisy}))
        self.assertIn('F13 collector failure: category=unknown', report)
        self.assertNotIn('[new branch]', report)


class DedupeTests(unittest.TestCase):
    def test_open_task_with_exact_code_gets_a_comment(self):
        runner = FakeRunner(logs={'3': RESIDUAL_LOG}, searches={
            'backend-go (role)': [
                {'code': 'CI-NIGHTLY-BACKEND-GO-ROLE', 'title': 'nightly: backend-go (role) red',
                 'status': 'in_progress', 'snippet': 'unrelated'},
                {'code': 'OTHER-1', 'title': 'something else', 'status': 'available',
                 'snippet': 'backend-go (role) mentioned'},
            ],
            'compose-e2e': [{'code': 'COMPOSE-E2E', 'title': 'compose-e2e nightly red',
                             'status': 'available'}],
            'odd-job': [],
        })
        report, write_failed, runner = run_triage(runner=runner)
        self.assertIn('commented on existing CI-NIGHTLY-BACKEND-GO-ROLE task (matched by code)',
                      report)
        self.assertIn('commented on existing COMPOSE-E2E task (matched by title)', report)
        self.assertIn('related open tasks not actioned: OTHER-1', report)
        self.assertEqual([kind for kind, _ in runner.writes].count('comment'), 2)
        self.assertEqual([kind for kind, _ in runner.writes].count('create'), 1)
        self.assertFalse(write_failed)

    def test_task_is_created_when_no_open_task_exists(self):
        runner = FakeRunner(logs={'3': RESIDUAL_LOG}, searches={
            'backend-go (role)': [{'code': 'UNRELATED', 'title': 'other work', 'status': 'done'}],
            'compose-e2e': [], 'odd-job': [],
        })
        report, _, runner = run_triage(runner=runner)
        create = [argv for argv in runner.calls if 'create' in argv]
        self.assertEqual(len(create), 3)
        argv = create[0]
        self.assertIn('CI-NIGHTLY-BACKEND-GO-ROLE', argv)
        self.assertIn('--epoch', argv)
        self.assertIn(triage_module.TT_EPOCH, argv)
        self.assertIn('--type', argv)
        self.assertIn('bug', argv)
        self.assertIn('nightly: backend-go (role) red 2026-12-04', argv)
        self.assertIn(RUN_URL, argv[argv.index('--description') + 1])
        self.assertIn('FAIL: TestRoleBan', argv[argv.index('--description') + 1])
        self.assertIn('created task CI-NIGHTLY-BACKEND-GO-ROLE', report)

    def test_closed_code_blocks_creation_and_is_reported(self):
        runner = FakeRunner(logs={'3': RESIDUAL_LOG}, searches={
            'backend-go (role)': [{'code': 'CI-NIGHTLY-BACKEND-GO-ROLE', 'title': 'old red',
                                   'status': 'done'}],
            'compose-e2e': [], 'odd-job': [],
        })
        report, _, runner = run_triage(runner=runner)
        self.assertIn('blocked: CI-NIGHTLY-BACKEND-GO-ROLE exists but is closed', report)
        self.assertNotIn('CI-NIGHTLY-BACKEND-GO-ROLE',
                         [code for kind, code in runner.writes if kind == 'create'])

    def test_search_failure_writes_nothing(self):
        runner = FakeRunner(logs={'3': RESIDUAL_LOG},
                            failures={'search:compose-e2e': 'tt unavailable'})
        report, write_failed, runner = run_triage(runner=runner)
        self.assertIn('TTenrec search for `compose-e2e` failed', report)
        self.assertTrue(write_failed)
        self.assertNotIn('CI-NIGHTLY-COMPOSE-E2E', [code for _, code in runner.writes])

    def test_dedupe_prefers_code_then_title(self):
        items = [{'code': 'X', 'title': 'compose-e2e red', 'status': 'available'},
                 {'code': 'CI-NIGHTLY-COMPOSE-E2E', 'title': 'unrelated', 'status': 'review'}]
        target, how, _ = triage_module.dedupe('compose-e2e', items, 'CI-NIGHTLY-COMPOSE-E2E')
        self.assertEqual((target['code'], how), ('CI-NIGHTLY-COMPOSE-E2E', 'code'))
        target, how, _ = triage_module.dedupe('compose-e2e', items[:1], 'CI-NIGHTLY-COMPOSE-E2E')
        self.assertEqual((target['code'], how), ('X', 'title'))

    def test_is_open_treats_done_and_archived_as_closed(self):
        self.assertTrue(triage_module.is_open({'status': 'waiting_for_human'}))
        self.assertFalse(triage_module.is_open({'status': 'done'}))
        self.assertFalse(triage_module.is_open({'status': 'review', 'archived': True}))


class DryRunTests(unittest.TestCase):
    def test_dry_run_issues_no_ttenrec_call(self):
        report, write_failed, runner = run_triage(dry_run=True)
        self.assertFalse(write_failed)
        self.assertEqual(runner.writes, [])
        self.assertFalse([argv for argv in runner.calls if 'search' in argv])
        self.assertFalse([argv for argv in runner.calls if 'task' in argv])
        self.assertIn('dry-run (GitHub reads only; no TTenrec call issued)', report)
        self.assertIn('dry-run: would dedupe and create CI-NIGHTLY-BACKEND-GO-ROLE', report)
        self.assertIn('| voice-history-audit | failure | CI-HISTORY |', report)

    def test_dry_run_still_reports_data_gaps(self):
        report, _, _ = run_triage(dry_run=True)
        self.assertIn('quarantined job `local-ci-parity` concluded `cancelled`', report)


class HelperTests(unittest.TestCase):
    def test_task_code_is_a_valid_tracker_code(self):
        code = triage_module.task_code('backend-go (role)')
        self.assertEqual(code, 'CI-NIGHTLY-BACKEND-GO-ROLE')
        self.assertLessEqual(len(triage_module.task_code('x' * 200)), 64)
        self.assertTrue(triage_module.task_code('!!!').startswith(triage_module.TASK_CODE_PREFIX))

    def test_quarantine_registry_is_parsed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'quarantine.json'
            path.write_text(json.dumps(QUARANTINE), encoding='utf-8')
            registry, gaps = triage_module.load_quarantine(path)
        self.assertEqual(set(registry), {'local-ci-parity', 'space-native-installer-integration'})
        self.assertEqual(gaps, [])

    def test_missing_job_id_is_a_data_gap(self):
        jobs = [{'name': 'no-id-job', 'conclusion': 'failure', 'steps': []}]
        runner = FakeRunner(jobs=jobs, searches={'no-id-job': []})
        report, _, _ = run_triage(runner=runner)
        self.assertIn('job `no-id-job` has no databaseId', report)

    def test_excerpt_falls_back_from_hits_to_signal_to_tail(self):
        strong = triage_module.LogCapture(True, tail=['plain tail'], signal=['weak error line'],
                                          strong=['##[error]exit code 1'])
        self.assertEqual(strong.excerpt(), '##[error]exit code 1')
        weak = triage_module.LogCapture(True, tail=['plain tail'], signal=['weak error line'])
        self.assertEqual(weak.excerpt(), 'weak error line')
        self.assertEqual(triage_module.LogCapture(True, tail=['plain tail']).excerpt(), 'plain tail')

    def test_unreadable_run_produces_a_report(self):
        runner = FakeRunner(failures={'list': 'gh run list failed'})
        report, write_failed, _ = run_triage(runner=runner)
        self.assertIn('run could not be read', report)
        self.assertTrue(write_failed)


class RunnerTests(unittest.TestCase):
    """The real subprocess wrapper, exercised with patched subprocess."""

    @staticmethod
    def runner(retries=3):
        return triage_module.Runner(retries=retries, delay=0, sleep=lambda _: None)

    def test_transient_failure_is_retried(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            if len(calls) < 3:
                return SimpleNamespace(returncode=1, stdout='', stderr='TLS handshake timeout')
            return SimpleNamespace(returncode=0, stdout='{"ok": true}', stderr='')

        with mock.patch.object(triage_module.subprocess, 'run', side_effect=fake_run):
            self.assertEqual(self.runner().json(['gh', 'run', 'list']), {'ok': True})
        self.assertEqual(len(calls), 3)

    def test_non_transient_failure_is_not_retried(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            return SimpleNamespace(returncode=2, stdout='', stderr='unknown flag --nope')

        with mock.patch.object(triage_module.subprocess, 'run', side_effect=fake_run):
            with self.assertRaises(triage_module.CommandError):
                self.runner().text(['tt', 'task', 'create'])
        self.assertEqual(len(calls), 1)

    def test_retry_budget_is_bounded(self):
        calls = []

        def fake_run(argv, **kwargs):
            calls.append(list(argv))
            return SimpleNamespace(returncode=1, stdout='', stderr='502 Bad Gateway')

        with mock.patch.object(triage_module.subprocess, 'run', side_effect=fake_run):
            with self.assertRaises(triage_module.CommandError):
                self.runner(retries=2).text(['gh', 'run', 'view'])
        self.assertEqual(len(calls), 2)

    def test_stream_collects_signature_hits_and_filters_noise(self):
        lines = ['job\tSTEP\t2026-12-04T02:35:48Z  * [new branch]   codex/x -> origin/codex/x',
                 'job\tSTEP\t2026-12-04T02:40:12Z NATIVE-P3 source rejected: bridge_master_event',
                 'job\tSTEP\t2026-12-04T02:40:12Z F13 collector failure: category=unknown '
                 'base_origin=fallback']
        process = SimpleNamespace(stdout=io.StringIO('\n'.join(lines) + '\n'), wait=lambda timeout=None: 0,
                                  kill=lambda: None)
        with mock.patch.object(triage_module.subprocess, 'Popen', return_value=process):
            capture = self.runner(retries=1).log(
                ['gh', 'run', 'view', '--job', '3', '--log-failed'],
                signatures=((0, 'F13 collector failure: category=unknown'),))
        self.assertTrue(capture.ok)
        self.assertEqual(capture.lines, 3)
        self.assertEqual(capture.matched, {0})
        self.assertIn('F13 collector failure: category=unknown', capture.excerpt(capture.hits))
        self.assertNotIn('[new branch]', capture.excerpt(capture.hits))
        self.assertNotIn('[new branch]', capture.excerpt())

    def test_stream_retries_transient_log_failure(self):
        attempts = []

        def factory(argv, stdout=None, stderr=None, **kwargs):
            attempts.append(list(argv))
            if len(attempts) == 1:
                stderr.write('502 Bad Gateway')
                return SimpleNamespace(stdout=io.StringIO(''), wait=lambda timeout=None: 1,
                                       kill=lambda: None)
            return SimpleNamespace(stdout=io.StringIO('##[error]exit code 1\n'),
                                   wait=lambda timeout=None: 0, kill=lambda: None)

        with mock.patch.object(triage_module.subprocess, 'Popen', side_effect=factory):
            capture = self.runner(retries=2).log(['gh', 'run', 'view', '--job', '1', '--log-failed'])
        self.assertTrue(capture.ok)
        self.assertEqual(len(attempts), 2)
        self.assertIn('exit code 1', capture.excerpt())


if __name__ == '__main__':
    unittest.main()
