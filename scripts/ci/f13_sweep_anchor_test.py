"""M2 Scope A unit tests for the F13 sweep-anchor qualification (A1-A7).

Fixtures are synthetic tempfile git repos (convention of f13_current_source_test.py):
a genesis sweep record (empty reviewed catalog) over a synthetic foundation, with
all digests computed from committed blob bytes (c88 rule). Module pins are patched
per test because SWEEP_RECORD_COMMIT/SWEEP_RECORD_SHA256 stay None until M3.
"""
import hashlib
import io
import json
import re
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import f13_current_source as current
import f13_production_source as production
import f13_sweep_anchor as sweep

# Frozen reason-code inventory (SCHEMA.md, M1). The module must not raise anything else.
REASONS = frozenset((
    'sweep_actual_root', 'sweep_actual_head', 'sweep_shallow', 'sweep_event',
    'sweep_record_not_pinned', 'sweep_record_missing', 'sweep_record_hash',
    'sweep_record_shape', 'sweep_record_version', 'sweep_record_status',
    'sweep_false_flags', 'sweep_foundation', 'sweep_foundation_tree',
    'sweep_foundation_ancestry', 'sweep_record_ancestor', 'sweep_record_direct_parent',
    'sweep_record_source_only', 'sweep_predecessor', 'sweep_predecessor_missing',
    'sweep_predecessor_chain', 'sweep_digest_shape', 'sweep_guarded_order',
    'sweep_owner_map_missing', 'sweep_owner_missing', 'sweep_proof_shape',
    'sweep_executed_carrier', 'sweep_guarded_drift', 'sweep_protected_drift',
    'sweep_archive', 'sweep_unit_closure', 'sweep_catalog_shape', 'sweep_catalog_owner',
    'duplicate_record_key', 'duplicate_guarded_owner'))

CLOSURE_VERSION = 'F13-SWEEP-ANCHOR-UNIT-CLOSURE-v1'
CATALOG_VERSION = 'F13-SWEEP-ANCHOR-CATALOG-v1'
REVIEW_TYPE = 'F13-SWEEP-ANCHOR-REVIEW-v1'


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


class SweepFixture:
    """Synthetic foundation + genesis record fixture in a fresh git repo.

    History: R0 (predecessor-record fixture for chain tests) -> foundation
    (guarded files, protected artifact, F54-archive zip, dummy carrier) ->
    record commit (direct child; record JSON + exactly three evidence files).
    With ``drift`` set, a drift commit modifies a guarded file on a side branch
    and the record's reviewed catalog admits exactly that drift; the record
    lineage is then merged with the drift lineage so HEAD contains both.
    """

    GUARDED = ('src/backend/voice/guarded_a.go', 'src/backend/voice/guarded_b.go')
    PROTECTED = ('docs/testing/native-p3-source-fixture/evidence.json',)
    CARRIER = 'scripts/ci/f13_sweep_anchor.py'  # dummy carrier bytes inside the fixture repo
    PREDECESSOR_PATH = 'docs/testing/f13-sweep-anchor-predecessor.json'

    def __init__(self, repo, drift=False, duplicate_entry=False, closure_drift=False,
                 catalog_variant=None, catalog_owner_broken=False, review_broken=False,
                 carrier=None):
        self.repo = Path(repo)
        self.closure_drift = closure_drift
        self.carrier_bytes = carrier if carrier is not None else b'# sweep-anchor carrier fixture bytes\n'
        self.git('init', '-q', '-b', 'master')
        self.git('config', 'user.name', 'Sweep Test')
        self.git('config', 'user.email', 'sweep@example.invalid')
        # R0: a predecessor-record fixture used by chain-block tests.
        self._write(self.PREDECESSOR_PATH,
                    json.dumps({'version': 'F13-SWEEP-ANCHOR-PREDECESSOR-FIXTURE-v1'},
                               sort_keys=True).encode())
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture predecessor record')
        self.predecessor_commit = self._head()
        self.predecessor_sha256 = self._blob_sha256(self.predecessor_commit, self.PREDECESSOR_PATH)
        # Foundation: guarded surface, protected artifact, archive, carrier.
        for path in self.GUARDED:
            self._write(path, 'package voice\n// %s\n' % path)
        for path in self.PROTECTED:
            self._write(path, b'{"fixture": "protected"}\n')
        self._write(self.CARRIER, self.carrier_bytes)
        self._write_archive()
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture foundation')
        self.foundation = self._head()
        self.foundation_tree = self.git('rev-parse', self.foundation + '^{tree}')
        self.archive_sha = self._blob_sha256(self.foundation, production.ARCHIVE_PATH)
        self.carrier_sha = self._blob_sha256(self.foundation, self.CARRIER)
        guarded = [self._guarded_row(self.foundation, path) for path in sorted(self.GUARDED)]
        protected = [dict(path=path, sha256=self._blob_sha256(self.foundation, path))
                     for path in sorted(self.PROTECTED)]
        owners = {path: self.git('log', '-1', '--format=%H', self.foundation, '--', path)
                  for path in self.GUARDED}
        drift_commit, entries = None, []
        if drift:
            drift_commit = self._make_drift_commit()
            entries.append(self._catalog_entry(drift_commit, self.GUARDED[0]))
            if duplicate_entry:
                second = self._second_drift_commit(drift_commit)
                entries.append(dict(commit=second, paths=[dict(
                    path=self.GUARDED[0],
                    blob=self.git('rev-parse', drift_commit + ':' + self.GUARDED[0]),
                    sha256=self._blob_sha256(drift_commit, self.GUARDED[0]),
                    owner=second)]))
        catalog = {'version': CATALOG_VERSION, 'entries': entries}
        if catalog_variant == 'version':
            catalog['version'] = 'F13-SWEEP-ANCHOR-CATALOG-v0'
        elif catalog_variant == 'row' and entries:
            del entries[0]['paths'][0]['owner']
        if catalog_owner_broken and entries:
            entries[0]['paths'][0]['owner'] = '0' * 40
        catalog_raw = json.dumps(catalog, sort_keys=True).encode()
        closure = self._closure_manifest()
        if closure_drift and closure['members']:
            closure['members'] = closure['members'][:-1]  # selection mismatch fixture
        closure_raw = json.dumps(closure, sort_keys=True).encode()
        review = self._review_manifest(closure, catalog_raw)
        if review_broken:
            review['reviewer'] = ''
        review_raw = json.dumps(review, sort_keys=True).encode()
        record = dict(
            version=sweep.VERSION, status='SOURCE_CONSUMPTION_CONTRACT_CLEAR',
            foundation=self.foundation, foundation_tree=self.foundation_tree,
            guarded_paths=guarded, protected_artifacts=protected,
            unit_closure=dict(path=sweep.PREFIX + 'unit-closure.json',
                              sha256=sha256(closure_raw)),
            archive=dict(path=production.ARCHIVE_PATH, sha256=self.archive_sha),
            executed_carrier=dict(path=self.CARRIER, sha256=self.carrier_sha),
            owner_map=owners,
            reviewed_catalog=dict(path=sweep.PREFIX + 'reviewed-catalog.json',
                                  sha256=sha256(catalog_raw)),
            predecessor=dict(genesis=True),
            source_review=dict(path=sweep.PREFIX + 'source-review.json',
                               sha256=sha256(review_raw)),
            runtime_pass=False, activation_authority=False,
            current_or_future_path_authority=False)
        self._write(sweep.PREFIX + 'unit-closure.json', closure_raw)
        self._write(sweep.PREFIX + 'reviewed-catalog.json', catalog_raw)
        self._write(sweep.PREFIX + 'source-review.json', review_raw)
        self._write(sweep.RECORD_PATH, json.dumps(record, sort_keys=True).encode())
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture sweep record')
        self.record_commit = self._head()
        self.record_sha256 = self._blob_sha256(self.record_commit, sweep.RECORD_PATH)
        # c88 rule: every embedded digest equals the committed blob digest.
        for name, raw in (('unit-closure.json', closure_raw), ('reviewed-catalog.json', catalog_raw),
                          ('source-review.json', review_raw)):
            committed = self._blob_sha256(self.record_commit, sweep.PREFIX + name)
            assert sha256(raw) == committed, 'fixture digest drift: ' + name
        if drift:
            self.git('merge', '--no-ff', '-qm', 'merge drift with record', 'drift')
        self.head = self._head()

    # -- git helpers ---------------------------------------------------------
    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args],
                                       stderr=subprocess.PIPE).decode().strip()

    def _head(self):
        return self.git('rev-parse', 'HEAD')

    def _write(self, path, data):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data if isinstance(data, bytes) else data.encode('utf-8'))

    def _blob_sha256(self, commit, path):
        oid = self.git('rev-parse', commit + ':' + path)
        raw = subprocess.check_output(['git', '-C', str(self.repo), 'cat-file', 'blob', oid])
        return sha256(raw)

    def _guarded_row(self, commit, path):
        oid = self.git('rev-parse', commit + ':' + path)
        raw = subprocess.check_output(['git', '-C', str(self.repo), 'cat-file', 'blob', oid])
        return dict(path=path, blob=oid, sha256=sha256(raw))

    def _write_archive(self):
        members = [('/unit/alpha.go', b'package alpha\n'),
                   ('/fixed3071-unit/beta.go', b'package beta\n'),
                   ('/original/gamma.txt', b'gamma\n'),
                   ('/excluded/delta.txt', b'delta\n')]
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
            logical = []
            for name, data in members:
                digest = sha256(data)
                archive.writestr('objects/' + digest, data)
                logical.append(dict(logical_path=name, bytes=len(data), sha256=digest))
            archive.writestr('transport-manifest.json',
                             json.dumps(dict(logical_files=logical), sort_keys=True).encode())
        self._write(production.ARCHIVE_PATH, buffer.getvalue())

    def _closure_manifest(self):
        with zipfile.ZipFile(io.BytesIO((self.repo / production.ARCHIVE_PATH).read_bytes())) as archive:
            manifest = json.loads(archive.read('transport-manifest.json'))
        selected = sorted((dict(logical_path=item['logical_path'], bytes=item['bytes'],
                                sha256=item['sha256'])
                           for item in manifest['logical_files']
                           if item['logical_path'].startswith(('/unit/', '/fixed3071-unit/',
                                                               '/original/'))),
                          key=lambda row: row['logical_path'])
        return dict(version=CLOSURE_VERSION,
                    archive=dict(path=production.ARCHIVE_PATH, sha256=self.archive_sha),
                    members=selected)

    def _review_manifest(self, closure, catalog_raw):
        return dict(type=REVIEW_TYPE, status='SOURCE_CONSUMPTION_CONTRACT_CLEAR',
                    foundation=self.foundation, foundation_tree=self.foundation_tree,
                    predecessor_record=None,
                    unit_closure_sha256=sha256(json.dumps(closure, sort_keys=True).encode()),
                    archive_sha256=self.archive_sha,
                    executed_carrier_sha256=self.carrier_sha,
                    reviewed_catalog_sha256=sha256(catalog_raw),
                    runtime_pass=False, activation_authority=False,
                    current_or_future_path_authority=False,
                    reviewer='Independent Fixture Reviewer',
                    limitations=['synthetic fixture review'])

    def _make_drift_commit(self):
        self.git('checkout', '-qb', 'drift')
        self._write(self.GUARDED[0], 'package voice\n// drifted guarded content\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'drift guarded surface')
        commit = self._head()
        self.git('checkout', '-q', 'master')
        return commit

    def _second_drift_commit(self, drift_commit):
        self.git('checkout', '-qb', 'drift2', drift_commit)
        self._write(self.GUARDED[1], 'package voice\n// unrelated drift\n')
        self.git('add', '.')
        self.git('commit', '-qm', 'second drift commit')
        commit = self._head()
        self.git('checkout', '-q', 'master')
        return commit

    def _catalog_entry(self, commit, path):
        row = self._guarded_row(commit, path)
        row['owner'] = commit
        return dict(commit=commit, paths=[row])


def pin_fixture(test, fx):
    """Patch the module pins (None until M3) and the production archive pin."""
    for name, value in (('SWEEP_RECORD_COMMIT', fx.record_commit),
                        ('SWEEP_RECORD_SHA256', fx.record_sha256)):
        patcher = mock.patch.object(sweep, name, value)
        patcher.start()
        test.addCleanup(patcher.stop)
    patcher = mock.patch.object(production, 'ARCHIVE_SHA', fx.archive_sha)
    patcher.start()
    test.addCleanup(patcher.stop)


class SweepTestCase(unittest.TestCase):
    # Override in a subclass to give the fixture foundation a specific carrier.
    CARRIER = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.fx = SweepFixture(self.repo, carrier=self.CARRIER)
        pin_fixture(self, self.fx)

    def qualify(self, **kwargs):
        args = dict(event='schedule', ref='refs/heads/master', event_sha=self.fx.head)
        args.update(kwargs)
        return sweep.qualify(self.repo, args['event'], args['ref'], args['event_sha'])

    def _record(self):
        raw = subprocess.check_output(
            ['git', '-C', str(self.repo), 'cat-file', 'blob',
             self.fx.git('rev-parse', self.fx.record_commit + ':' + sweep.RECORD_PATH)])
        return json.loads(raw)


class SweepGateTest(SweepTestCase):
    """A1: event/ref/shallow branch binding."""

    def test_schedule_and_dispatch_on_master_qualify(self):
        for event in ('schedule', 'workflow_dispatch'):
            binding = self.qualify(event=event)
            self.assertEqual(binding['record'], self.fx.record_commit)
            self.assertEqual(binding['foundation'], self.fx.foundation)

    def test_wrong_ref_rejected(self):
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_event'):
            self.qualify(ref='refs/heads/feature')

    def test_push_and_pull_request_never_take_sweep_path(self):
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_event'):
            self.qualify(event='push')
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_event'):
            self.qualify(event='pull_request', ref='refs/pull/1/merge')

    def test_event_sha_must_equal_head(self):
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_actual_head'):
            self.qualify(event_sha='0' * 40)

    def test_shallow_repository_rejected(self):
        clone = self.repo.parent / (self.repo.name + '-shallow')
        # Local clones ignore --depth; the file:// protocol produces a real shallow clone.
        result = subprocess.run(['git', 'clone', '--depth', '1', self.repo.resolve().as_uri(),
                                 str(clone)], capture_output=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            subprocess.check_output(['git', '-C', str(clone), 'rev-parse',
                                     '--is-shallow-repository']).decode().strip(), 'true')
        head = subprocess.check_output(['git', '-C', str(clone), 'rev-parse', 'HEAD']).decode().strip()
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_shallow'):
            sweep.qualify(clone, 'schedule', 'refs/heads/master', head)


class SweepRecordTest(SweepTestCase):
    """A2: record pinning, exact key set, version/status/flags, foundation, predecessor."""

    def test_not_pinned_until_m3(self):
        with mock.patch.object(sweep, 'SWEEP_RECORD_COMMIT', None), \
                mock.patch.object(sweep, 'SWEEP_RECORD_SHA256', None):
            with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_not_pinned'):
                self.qualify()

    def test_pinned_hash_mismatch_rejected(self):
        with mock.patch.object(sweep, 'SWEEP_RECORD_SHA256', '0' * 64):
            with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_hash'):
                self.qualify()

    def test_missing_record_commit_rejected(self):
        with mock.patch.object(sweep, 'SWEEP_RECORD_COMMIT', 'f' * 40):
            with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_missing'):
                self.qualify()

    def test_missing_predecessor_block_rejected(self):
        record = self._record()
        del record['predecessor']
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_predecessor_missing'):
            sweep.validate_record(record)

    def test_missing_or_extra_top_level_key_rejected(self):
        record = self._record()
        del record['archive']
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_shape'):
            sweep.validate_record(record)
        record = self._record()
        record['extra'] = 1
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_shape'):
            sweep.validate_record(record)

    def test_false_flags_must_be_literal_false(self):
        for value in (True, 0, 'false'):
            record = self._record()
            record['runtime_pass'] = value
            with self.assertRaisesRegex(sweep.Rejected, 'sweep_false_flags'):
                sweep.validate_record(record)

    def test_version_and_status_frozen(self):
        record = self._record()
        record['version'] = 'F13-SWEEP-ANCHOR-v2'
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_version'):
            sweep.validate_record(record)
        record = self._record()
        record['status'] = 'OPEN'
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_status'):
            sweep.validate_record(record)

    def test_nonhex_digests_rejected(self):
        record = self._record()
        record['guarded_paths'][0]['sha256'] = 'zz' * 32
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_digest_shape'):
            sweep._check_guarded_manifest(self.repo, record)
        record = self._record()
        record['guarded_paths'][0]['blob'] = 'XYZ'
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_digest_shape'):
            sweep._check_guarded_manifest(self.repo, record)
        record = self._record()
        record['foundation'] = 'not-a-commit'
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_foundation'):
            sweep._check_foundation(self.repo, record)
        record = self._record()
        record['foundation_tree'] = 'ZZ' + 'a' * 38
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_foundation'):
            sweep._check_foundation(self.repo, record)

    def test_guarded_rows_sorted_and_unique(self):
        record = self._record()
        record['guarded_paths'] = list(reversed(record['guarded_paths']))
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_guarded_order'):
            sweep._check_guarded_manifest(self.repo, record)
        record = self._record()
        record['guarded_paths'].append(dict(record['guarded_paths'][0]))
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_guarded_order'):
            sweep._check_guarded_manifest(self.repo, record)

    def test_owner_map_required_and_covering(self):
        record = self._record()
        record['owner_map'] = {}
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_owner_map_missing'):
            sweep._check_owner_map(record)
        record = self._record()
        record['owner_map'].pop(self.fx.GUARDED[0])
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_owner_missing'):
            sweep._check_owner_map(record)

    def test_foundation_tree_and_ancestry(self):
        record = self._record()
        record['foundation_tree'] = 'a' * 40
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_foundation_tree'):
            sweep._check_foundation(self.repo, record)
        self.fx.git('checkout', '-qb', 'orphan', self.fx.predecessor_commit)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_foundation_ancestry'):
            sweep._check_foundation(self.repo, self._record())

    def test_record_commit_must_be_direct_child_and_source_only(self):
        record = self._record()
        record['foundation'] = self.fx.predecessor_commit
        with mock.patch.object(sweep, 'SWEEP_RECORD_COMMIT', self.fx.record_commit):
            with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_direct_parent'):
                sweep._check_record_commit(self.repo, record)
        # A child commit that touches a guarded path is not source-only.
        self.fx.git('checkout', '-qb', 'bad-record', self.fx.foundation)
        self.fx._write(self.fx.GUARDED[0], 'package voice\n// tampered\n')
        self.fx.git('add', '.')
        self.fx.git('commit', '-qm', 'bad record')
        bad = self.fx._head()  # HEAD stays on the bad commit: it is its own ancestor.
        with mock.patch.object(sweep, 'SWEEP_RECORD_COMMIT', bad):
            with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_source_only'):
                sweep._check_record_commit(self.repo, self._record())

    def test_record_must_be_ancestor_of_head(self):
        self.fx.git('checkout', '-qb', 'orphan', self.fx.predecessor_commit)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_record_ancestor'):
            sweep._check_record_commit(self.repo, self._record())

    def test_predecessor_block_shapes(self):
        for bad in ({}, {'genesis': False}, {'genesis': True, 'record': 'a' * 40}):
            record = self._record()
            record['predecessor'] = bad
            with self.assertRaisesRegex(sweep.Rejected, 'sweep_predecessor'):
                sweep._check_predecessor(self.repo, record)

    def test_predecessor_chain_accepted(self):
        record = self._record()
        record['predecessor'] = dict(record=self.fx.predecessor_commit,
                                     path=self.fx.PREDECESSOR_PATH,
                                     sha256=self.fx.predecessor_sha256,
                                     carrier=self.fx.foundation)
        sweep._check_predecessor(self.repo, record)  # genesis-free chain admitted

    def test_predecessor_chain_rejected(self):
        record = self._record()
        record['predecessor'] = dict(record=self.fx.predecessor_commit,
                                     path=self.fx.PREDECESSOR_PATH,
                                     sha256='0' * 64, carrier=self.fx.foundation)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_predecessor_chain'):
            sweep._check_predecessor(self.repo, record)
        record = self._record()
        record['predecessor'] = dict(record=self.fx.predecessor_commit,
                                     path='docs/testing/missing.json',
                                     sha256=self.fx.predecessor_sha256,
                                     carrier=self.fx.foundation)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_predecessor_chain'):
            sweep._check_predecessor(self.repo, record)

    def test_duplicate_record_key_rejected(self):
        # A chained record blob with duplicate JSON keys fails closed.
        self.fx.git('checkout', '-qb', 'dupkeys')
        self.fx._write(self.fx.PREDECESSOR_PATH, b'{"genesis": true, "genesis": true}')
        self.fx.git('add', '.')
        self.fx.git('commit', '-qm', 'duplicate keys')
        dup = self.fx._head()
        self.fx.git('checkout', '-q', 'master')
        record = self._record()
        record['predecessor'] = dict(record=dup, path=self.fx.PREDECESSOR_PATH,
                                     sha256=self.fx._blob_sha256(dup, self.fx.PREDECESSOR_PATH),
                                     carrier=self.fx.foundation)
        with self.assertRaisesRegex(sweep.Rejected, 'duplicate_record_key'):
            sweep._check_predecessor(self.repo, record)

    def test_reason_inventory_is_frozen(self):
        self.assertEqual(sweep.REASONS, REASONS)
        source = Path(sweep.__file__).read_text(encoding='utf-8')
        used = set(re.findall(r"['\"]((?:sweep|duplicate)_[a-z_]+)['\"]", source))
        self.assertTrue(used)
        self.assertTrue(used <= REASONS, used - REASONS)


class SweepCarrierTest(SweepTestCase):
    """A3: executed-carrier self-binding (SCHEMA executed_carrier)."""

    def test_carrier_pin_matches_foundation_blob(self):
        record = self._record()
        digest = self.fx._blob_sha256(self.fx.foundation, sweep.CARRIER_PATH)
        self.assertEqual(record['executed_carrier']['sha256'], digest)
        binding = self.qualify()
        self.assertEqual(binding['record'], self.fx.record_commit)

    def test_working_tree_carrier_drift_rejected(self):
        self.fx._write(sweep.CARRIER_PATH, b'# tampered carrier bytes\n')  # uncommitted
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_executed_carrier'):
            self.qualify()

    def test_carrier_path_frozen(self):
        record = self._record()
        record['executed_carrier']['path'] = 'scripts/ci/other_verifier.py'
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_proof_shape'):
            sweep._check_executed_carrier(self.repo, record)

    def test_carrier_pin_must_match_foundation_blob(self):
        record = self._record()
        record['executed_carrier']['sha256'] = '0' * 64
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_executed_carrier'):
            sweep._check_executed_carrier(self.repo, record)


class SweepCarrierRepinTest(SweepTestCase):
    """A3 identity-repin delta (SCHEMA.md reason table "modulo the identity-repin
    delta"; RECORD_PUBLICATION.md step 7: the M3 follow-up commit's carrier delta
    is limited to the two identity pins). The foundation carrier carries the two
    module-level identity-pin assignments (pre-M3 ``None``); the working tree may
    re-pin exactly those lines to the pinned record identity, and nothing else may
    change."""

    CARRIER = (b'# sweep-anchor carrier fixture bytes\n'
               b'SWEEP_RECORD_COMMIT = None  # pre-M3 pin\n'
               b'SWEEP_RECORD_SHA256 = None\n'
               b'# trailing non-pin line\n')

    def _repinned(self):
        return (b'# sweep-anchor carrier fixture bytes\n'
                b"SWEEP_RECORD_COMMIT = '%s'\n" % self.fx.record_commit.encode('ascii') +
                b"SWEEP_RECORD_SHA256 = '%s'\n" % self.fx.record_sha256.encode('ascii') +
                b'# trailing non-pin line\n')

    def test_identity_repin_delta_admitted(self):
        # The M3 landing: working tree re-pins exactly the two identity pins to the
        # pinned record; every other byte is identical to the foundation blob.
        self.fx._write(sweep.CARRIER_PATH, self._repinned())  # uncommitted
        binding = self.qualify()
        self.assertEqual(binding['record'], self.fx.record_commit)

    def test_nonpin_drift_beside_repin_rejected(self):
        # A non-pin line changed alongside the re-pin is arbitrary carrier drift.
        data = self._repinned().replace(b'# trailing non-pin line\n',
                                        b'# tampered trailing line\n')
        self.fx._write(sweep.CARRIER_PATH, data)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_executed_carrier'):
            self.qualify()

    def test_pin_line_dropped_rejected(self):
        # Dropping an identity-pin line changes the pin-line structure -> reject.
        data = (b'# sweep-anchor carrier fixture bytes\n'
                b"SWEEP_RECORD_COMMIT = '%s'\n" % self.fx.record_commit.encode('ascii') +
                b'# trailing non-pin line\n')
        self.fx._write(sweep.CARRIER_PATH, data)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_executed_carrier'):
            self.qualify()

    def test_extra_nonpin_line_beside_repin_rejected(self):
        # Inserting any extra non-pin line is arbitrary carrier drift.
        data = self._repinned() + b'# injected line\n'
        self.fx._write(sweep.CARRIER_PATH, data)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_executed_carrier'):
            self.qualify()



class SweepSurfaceTest(SweepTestCase):
    """A4: runtime guarded/protected/archive surfaces (SCHEMA runtime obligations)."""

    def _commit(self, path, data):
        self.fx._write(path, data)
        self.fx.git('add', '.')
        self.fx.git('commit', '-qm', 'surface drift')
        return self.fx._head()

    def test_guarded_drift_without_admission_rejected(self):
        head = self._commit(self.fx.GUARDED[0], 'package voice\n// unreviewed drift\n')
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_guarded_drift'):
            self.qualify(event_sha=head)

    def test_guarded_deletion_rejected(self):
        self.fx.git('rm', '-q', self.fx.GUARDED[0])
        self.fx.git('commit', '-qm', 'delete guarded')
        head = self.fx._head()
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_guarded_drift'):
            self.qualify(event_sha=head)

    def test_nonguarded_drift_admitted(self):
        head = self._commit('docs/notes/ordinary.txt', 'ordinary CI change\n')
        binding = self.qualify(event_sha=head)  # D3: non-guarded drift stays admitted
        self.assertEqual(binding['record'], self.fx.record_commit)

    def test_protected_drift_rejected(self):
        head = self._commit(self.fx.PROTECTED[0], b'{"fixture": "tampered"}\n')
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_protected_drift'):
            self.qualify(event_sha=head)

    def test_archive_drift_rejected(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('transport-manifest.json', b'{}')
            archive.writestr('objects/' + '0' * 64, b'tampered')
        head = self._commit(production.ARCHIVE_PATH, buffer.getvalue())
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_archive'):
            self.qualify(event_sha=head)

    def test_admission_requires_entry_commit_ancestor(self):
        self.fx.git('checkout', '-qb', 'unmerged', self.fx.foundation)
        self.fx._write(self.fx.GUARDED[0], 'package voice\n// unmerged drift\n')
        self.fx.git('add', '.')
        self.fx.git('commit', '-qm', 'unmerged drift')
        unmerged = self.fx._head()
        self.fx.git('checkout', '-q', 'master')
        self._commit(self.fx.GUARDED[0], 'package voice\n// committed drift\n')
        record = self._record()
        entry = dict(commit=unmerged, paths=[dict(
            path=self.fx.GUARDED[0],
            blob=self.fx.git('rev-parse', unmerged + ':' + self.fx.GUARDED[0]),
            sha256=self.fx._blob_sha256(unmerged, self.fx.GUARDED[0]),
            owner=unmerged)])
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_guarded_drift'):
            sweep._check_guarded_drift(self.repo, record, [entry])

    def test_admission_rows_verified_against_entry_tree(self):
        self._commit(self.fx.GUARDED[0], 'package voice\n// committed drift\n')
        record = self._record()
        entry = dict(commit=self.fx.foundation, paths=[dict(
            path=self.fx.GUARDED[0], blob='0' * 40, sha256='0' * 64,
            owner=self.fx.foundation)])
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_guarded_drift'):
            sweep._check_guarded_drift(self.repo, record, [entry])


class SweepCatalogTest(unittest.TestCase):
    """A4/A5: reviewed-catalog admission, closure selection, review proof (variant fixtures)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _fixture(self, name, **kwargs):
        repo = Path(self.tmp.name) / name
        repo.mkdir(parents=True, exist_ok=True)
        fx = SweepFixture(repo, **kwargs)
        pin_fixture(self, fx)
        return fx

    def _qualify(self, fx):
        return sweep.qualify(fx.repo, 'schedule', 'refs/heads/master', fx.head)

    def test_catalog_admits_reviewed_drift(self):
        fx = self._fixture('admit', drift=True)
        binding = self._qualify(fx)
        self.assertEqual(binding['record'], fx.record_commit)
        self.assertEqual(binding['foundation'], fx.foundation)

    def test_duplicate_path_in_two_entries_rejected(self):
        fx = self._fixture('dup', drift=True, duplicate_entry=True)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_catalog_owner'):
            self._qualify(fx)

    def test_absent_entry_owner_rejected(self):
        fx = self._fixture('owner', drift=True, catalog_owner_broken=True)
        with self.assertRaisesRegex(sweep.Rejected, 'duplicate_guarded_owner'):
            self._qualify(fx)

    def test_catalog_version_frozen(self):
        fx = self._fixture('catver', drift=True, catalog_variant='version')
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_catalog_shape'):
            self._qualify(fx)

    def test_catalog_row_keys_exact(self):
        fx = self._fixture('catrow', drift=True, catalog_variant='row')
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_catalog_shape'):
            self._qualify(fx)

    def test_closure_selection_mismatch_rejected(self):
        fx = self._fixture('closure', closure_drift=True)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_unit_closure'):
            self._qualify(fx)

    def test_review_content_rejected(self):
        fx = self._fixture('review', review_broken=True)
        with self.assertRaisesRegex(sweep.Rejected, 'sweep_proof_shape'):
            self._qualify(fx)


class SweepOwnerTest(SweepTestCase):
    """A5: runtime owner uniqueness (SCHEMA owner_map runtime recheck)."""

    def test_absent_owner_commit_rejected(self):
        record = self._record()
        record['owner_map'] = {path: '0' * 40 for path in self.fx.GUARDED}
        with self.assertRaisesRegex(sweep.Rejected, 'duplicate_guarded_owner'):
            sweep._check_owner_uniqueness(self.repo, record, set(), None)

    def test_nonancestor_owner_commit_rejected(self):
        self.fx.git('checkout', '-qb', 'side', self.fx.foundation)
        self.fx._write('docs/notes/side.txt', 'side branch\n')
        self.fx.git('add', '.')
        self.fx.git('commit', '-qm', 'side owner commit')
        side = self.fx._head()
        self.fx.git('checkout', '-q', 'master')
        record = self._record()
        record['owner_map'] = {path: side for path in self.fx.GUARDED}
        with self.assertRaisesRegex(sweep.Rejected, 'duplicate_guarded_owner'):
            sweep._check_owner_uniqueness(self.repo, record, set(), None)

    def test_admitted_entry_owner_used_for_drifted_path(self):
        record = self._record()
        admitted = dict(commit=self.fx.record_commit, paths=[dict(
            path=self.fx.GUARDED[0], blob='0' * 40, sha256='0' * 64,
            owner=self.fx.record_commit)])
        sweep._check_owner_uniqueness(self.repo, record, {self.fx.GUARDED[0]}, admitted)


if __name__ == '__main__':
    unittest.main()
