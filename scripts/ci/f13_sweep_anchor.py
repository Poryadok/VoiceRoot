"""Master sweep-anchor qualification for voice-history-audit runs (M2, pre-pin).

An additional, independently typed qualification path for ``schedule`` /
``workflow_dispatch`` events bound to ``refs/heads/master`` (the master
sweep-anchor identity of the F13/F54 history-audit ExecPlan). It is layered
beside — never inside — the predecessor contracts: ``bridge_master_event``,
``release_master_event``, ``_production_qualify``, the ``native_p3_active``
guard, ``duplicate_guarded_owner`` and FALSE_FLAGS stay untouched, and push /
PR-merge events never take this path.

Record schema and the frozen reason-code inventory:
``docs/testing/f13-sweep-anchor-v1/SCHEMA.md`` (M1 design freeze). The pins
``SWEEP_RECORD_COMMIT`` / ``SWEEP_RECORD_SHA256`` stay ``None`` until the M3
successor ceremony lands them; until then every qualification rejects with
``sweep_record_not_pinned`` so M2 commits stay safe.

Reason-mapping notes (the inventory is frozen and exhaustive; checks without a
dedicated code reuse the closest fail-closed code):

- proof-object resolution failures (wrong keys/path rules, missing entry, wrong
  mode, byte mismatch) raise ``sweep_proof_shape``; digest/OID shape failures
  raise ``sweep_digest_shape`` (foundation/tree use ``sweep_foundation``).
- a record whose guarded manifest does not describe its foundation raises
  ``sweep_guarded_drift`` — the same code as the runtime equality obligation.
- git plumbing errors surface as the predecessor ``git_*`` reasons (fail-closed).
"""
import hashlib
import re
import subprocess
from pathlib import Path, PurePosixPath

import f13_current_source as current
import f13_native_p3_source as legacy
import f13_release_source as release

VERSION = 'F13-SWEEP-ANCHOR-v1'
STATUS = 'SOURCE_CONSUMPTION_CONTRACT_CLEAR'
RECORD_PATH = 'docs/testing/f13-sweep-anchor-v1.json'
PREFIX = 'docs/testing/f13-sweep-anchor-v1/'
CARRIER_PATH = 'scripts/ci/f13_sweep_anchor.py'
EVENTS = ('schedule', 'workflow_dispatch')
MASTER_REF = 'refs/heads/master'
RECORD_KEYS = frozenset((
    'version', 'status', 'foundation', 'foundation_tree',
    'guarded_paths', 'protected_artifacts', 'unit_closure', 'archive', 'executed_carrier',
    'owner_map', 'reviewed_catalog', 'predecessor', 'source_review',
    *current.FALSE_FLAGS))
FALSE_FLAGS = current.FALSE_FLAGS
SWEEP_RECORD_COMMIT = None  # The M3 successor ceremony lands this pin (RECORD_PUBLICATION.md step 7).
SWEEP_RECORD_SHA256 = None
ROOT = Path(__file__).resolve().parents[2]

Rejected = legacy.Rejected
require = legacy.require
git = legacy.git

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

SHA256_RE = re.compile(r'[0-9a-f]{64}')
OID_RE = re.compile(r'[0-9a-f]{40}')


def _sha256(raw):
    return hashlib.sha256(raw).hexdigest()


def _digest_shape(value):
    require(isinstance(value, str) and SHA256_RE.fullmatch(value), 'sweep_digest_shape')


def _oid_shape(value):
    require(isinstance(value, str) and OID_RE.fullmatch(value), 'sweep_digest_shape')


def _path_shape(value):
    """Predecessor path/proof rules with sweep reason codes (SCHEMA.md validation summary)."""
    require(isinstance(value, str) and value and not re.search(r'[\s\x00-\x1f:]', value),
            'sweep_proof_shape')
    parsed = PurePosixPath(value)
    require(not parsed.is_absolute() and str(parsed) == value and '..' not in parsed.parts,
            'sweep_proof_shape')
    return value


def _tree(repo, revision):
    """Tree entries without the predecessor lru_cache: HEAD is a moving pointer."""
    result = {}
    for row in git(repo, 'ls-tree', '-rz', revision).split(b'\0'):
        if row:
            meta, name = row.decode().split('\t', 1)
            mode, kind, value = meta.split()
            result[name] = dict(mode=mode, type=kind, oid=value)
    return result


def _ancestor(repo, older, newer, reason):
    result = subprocess.run(['git', '--no-replace-objects', '-C', str(repo), 'merge-base',
                             '--is-ancestor', older, newer], capture_output=True, check=False)
    require(result.returncode == 0, reason)


def check_event(repo, event, ref, event_sha):
    """A1 branch binding: non-shallow ∧ event_sha == HEAD ∧ schedule/dispatch on master.

    Failure raises Rejected with sweep_shallow / sweep_actual_head / sweep_event
    (the A1 RED spec's "False" cases); pass returns None.
    """
    require(git(repo, 'rev-parse', '--is-shallow-repository').strip() == b'false', 'sweep_shallow')
    require(git(repo, 'rev-parse', 'HEAD').decode().strip() == event_sha, 'sweep_actual_head')
    require(event in EVENTS and ref == MASTER_REF, 'sweep_event')


def validate_record(record):
    """A2: exact 16-key set, frozen version/status, FALSE_FLAGS never set."""
    require(isinstance(record, dict), 'sweep_record_shape')
    require('predecessor' in record, 'sweep_predecessor_missing')
    require(set(record) == set(RECORD_KEYS), 'sweep_record_shape')
    require(record['version'] == VERSION, 'sweep_record_version')
    require(record['status'] == STATUS, 'sweep_record_status')
    require(all(record[key] is False for key in FALSE_FLAGS), 'sweep_false_flags')


def load_record(repo):
    """A2: pinned record blob -> validated record JSON (pins land only at M3)."""
    require(SWEEP_RECORD_COMMIT is not None and SWEEP_RECORD_SHA256 is not None,
            'sweep_record_not_pinned')
    _oid_shape(SWEEP_RECORD_COMMIT)
    _digest_shape(SWEEP_RECORD_SHA256)
    present = subprocess.run(['git', '--no-replace-objects', '-C', str(repo), 'rev-parse',
                              '--verify', '--quiet', SWEEP_RECORD_COMMIT + '^{commit}'],
                             capture_output=True, check=False)
    require(present.returncode == 0, 'sweep_record_missing')
    meta = legacy.entry(repo, SWEEP_RECORD_COMMIT, RECORD_PATH)
    require(meta is not None and meta['mode'] == '100644' and meta['type'] == 'blob',
            'sweep_record_missing')
    raw = git(repo, 'cat-file', 'blob', meta['oid'])
    require(_sha256(raw) == SWEEP_RECORD_SHA256, 'sweep_record_hash')
    record = release.read_json(raw)
    validate_record(record)
    return record


def _check_foundation(repo, record):
    require(isinstance(record['foundation'], str) and OID_RE.fullmatch(record['foundation']),
            'sweep_foundation')
    require(isinstance(record['foundation_tree'], str) and OID_RE.fullmatch(record['foundation_tree']),
            'sweep_foundation')
    require(git(repo, 'rev-parse', record['foundation'] + '^{tree}').decode().strip()
            == record['foundation_tree'], 'sweep_foundation_tree')
    _ancestor(repo, record['foundation'], 'HEAD', 'sweep_foundation_ancestry')


def _check_record_commit(repo, record):
    """The pinned record commit is a HEAD ancestor, a direct child of the foundation,
    and source-only (record path + evidence prefix additions, no deletions/edits)."""
    commit = SWEEP_RECORD_COMMIT
    _ancestor(repo, commit, 'HEAD', 'sweep_record_ancestor')
    parents = git(repo, 'rev-list', '--parents', '-n', '1', commit).decode().split()
    require(parents == [commit, record['foundation']], 'sweep_record_direct_parent')
    before, after = _tree(repo, record['foundation']), _tree(repo, commit)
    require(not set(before) - set(after), 'sweep_record_source_only')
    changed = (set(after) - set(before)) | {path for path in set(before) & set(after)
                                            if before[path]['oid'] != after[path]['oid']}
    require(all(path == RECORD_PATH or path.startswith(PREFIX) for path in changed),
            'sweep_record_source_only')


def _check_predecessor(repo, record):
    """Proof obligation 2: genesis marker or a full chain block verified against Git."""
    predecessor = record['predecessor']
    require(isinstance(predecessor, dict), 'sweep_predecessor')
    if set(predecessor) == {'genesis'}:
        require(predecessor['genesis'] is True, 'sweep_predecessor')
        return
    require(set(predecessor) == {'record', 'path', 'sha256', 'carrier'}, 'sweep_predecessor')
    _oid_shape(predecessor['record'])
    _oid_shape(predecessor['carrier'])
    _digest_shape(predecessor['sha256'])
    require(isinstance(predecessor['path'], str) and predecessor['path'].startswith('docs/testing/'),
            'sweep_predecessor')
    _path_shape(predecessor['path'])
    meta = legacy.entry(repo, predecessor['record'], predecessor['path'])
    require(meta is not None and meta['mode'] == '100644' and meta['type'] == 'blob',
            'sweep_predecessor_chain')
    raw = git(repo, 'cat-file', 'blob', meta['oid'])
    require(_sha256(raw) == predecessor['sha256'], 'sweep_predecessor_chain')
    require(isinstance(release.read_json(raw), dict), 'sweep_predecessor_chain')
    _ancestor(repo, predecessor['record'], record['foundation'], 'sweep_predecessor_chain')


def _check_guarded_manifest(repo, record):
    """A2: guarded manifest shape/order/digests, materialized exactly at the foundation."""
    rows = record['guarded_paths']
    require(isinstance(rows, list), 'sweep_record_shape')
    names = []
    for row in rows:
        require(isinstance(row, dict) and set(row) == {'path', 'blob', 'sha256'},
                'sweep_record_shape')
        _path_shape(row['path'])
        _oid_shape(row['blob'])
        _digest_shape(row['sha256'])
        names.append(row['path'])
    require(names == sorted(set(names)), 'sweep_guarded_order')
    foundation = _tree(repo, record['foundation'])
    for row in rows:
        entry = foundation.get(row['path'])
        require(entry is not None and entry['mode'] == '100644' and entry['type'] == 'blob'
                and entry['oid'] == row['blob'], 'sweep_guarded_drift')
        require(_sha256(git(repo, 'cat-file', 'blob', row['blob'])) == row['sha256'],
                'sweep_guarded_drift')


def _check_owner_map(record):
    """A2: non-empty owner map covering every guarded path."""
    owners = record['owner_map']
    require(isinstance(owners, dict) and owners, 'sweep_owner_map_missing')
    for path, owner in owners.items():
        _path_shape(path)
        _oid_shape(owner)
    require({row['path'] for row in record['guarded_paths']} <= set(owners), 'sweep_owner_missing')


def qualify(repo, event, ref, event_sha):
    """The sweep-anchor qualification entry point (M2 A1-A2 slice; runtime checks land next)."""
    repo = Path(repo).resolve()
    check_event(repo, event, ref, event_sha)
    record = load_record(repo)
    _check_foundation(repo, record)
    _check_record_commit(repo, record)
    _check_predecessor(repo, record)
    _check_guarded_manifest(repo, record)
    _check_owner_map(record)
    return dict(record=SWEEP_RECORD_COMMIT, record_sha256=SWEEP_RECORD_SHA256,
                foundation=record['foundation'], foundation_tree=record['foundation_tree'],
                event=dict(name=event, ref=ref, sha=event_sha))
