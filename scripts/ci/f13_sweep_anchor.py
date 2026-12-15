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
import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import zipfile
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

SOURCE_REVIEW_TYPE = 'F13-SWEEP-ANCHOR-REVIEW-v1'
REVIEW_PATH = PREFIX + 'source-review.json'
REVIEW_KEYS = frozenset(('type', 'status', 'foundation', 'foundation_tree',
                         'predecessor_record', 'unit_closure_sha256', 'archive_sha256',
                         'executed_carrier_sha256', 'reviewed_catalog_sha256',
                         'reviewer', 'limitations', *current.FALSE_FLAGS))
CATALOG_VERSION = 'F13-SWEEP-ANCHOR-CATALOG-v1'
CATALOG_PATH = PREFIX + 'reviewed-catalog.json'
CATALOG_ROW_KEYS = frozenset(('path', 'blob', 'sha256', 'owner'))
PROTECTED_ROW_KEYS = frozenset(('path', 'sha256'))
CLOSURE_VERSION = 'F13-SWEEP-ANCHOR-UNIT-CLOSURE-v1'
CLOSURE_PATH = PREFIX + 'unit-closure.json'
TRANSPORT_MANIFEST_NAME = 'transport-manifest.json'
TRANSPORT_PREFIXES = ('/unit/', '/fixed3071-unit/', '/original/')
RECORD_KEYS = frozenset((
    'version', 'status', 'foundation', 'foundation_tree',
    'guarded_paths', 'protected_artifacts', 'unit_closure', 'archive', 'executed_carrier',
    'owner_map', 'reviewed_catalog', 'predecessor', 'source_review',
    *current.FALSE_FLAGS))
FALSE_FLAGS = current.FALSE_FLAGS
SWEEP_RECORD_COMMIT = '2c2faeb306c96a55d579cc7c928b3047e7404867'
SWEEP_RECORD_SHA256 = 'a6cab67a5d2c65e081a0b5e5278153d6d2a0ee677b1aa4a679a98681629479ca'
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


def _resolve_proof(repo, revision, proof, expected_path):
    """Resolve a ``{path, sha256}`` proof object at ``revision`` to committed bytes.

    The path is frozen per proof (SCHEMA field specs); any shape/mode/byte failure
    rejects with ``sweep_proof_shape`` (module docstring reason mapping)."""
    require(isinstance(proof, dict) and set(proof) == {'path', 'sha256'}, 'sweep_proof_shape')
    _path_shape(proof['path'])
    require(proof['path'] == expected_path, 'sweep_proof_shape')
    _digest_shape(proof['sha256'])
    entry = _tree(repo, revision).get(proof['path'])
    require(entry is not None and entry['mode'] == '100644' and entry['type'] == 'blob',
            'sweep_proof_shape')
    raw = git(repo, 'cat-file', 'blob', entry['oid'])
    require(_sha256(raw) == proof['sha256'], 'sweep_proof_shape')
    return raw


# The two module-level identity-pin assignments the M3 follow-up commit re-pins
# (RECORD_PUBLICATION.md step 7). SCHEMA.md reason table admits the working-tree
# carrier "modulo the identity-repin delta": these lines may carry the pinned
# record identity; every other carrier byte is frozen at the foundation.
IDENTITY_PIN_RE = re.compile(rb'^(?:SWEEP_RECORD_COMMIT|SWEEP_RECORD_SHA256) = ', re.M)


def _split_identity_pins(raw):
    """Split carrier bytes into ``(non-pin lines, pin lines)``, order preserved."""
    lines = raw.split(b'\n')
    pins = [line for line in lines if IDENTITY_PIN_RE.match(line)]
    rest = [line for line in lines if not IDENTITY_PIN_RE.match(line)]
    return rest, pins


def _check_executed_carrier(repo, record):
    """A3: executed-verifier self-binding (SCHEMA executed_carrier).

    The pinned digest is the SHA256 of the committed carrier blob at the
    foundation. The working-tree carrier must equal those bytes modulo the
    identity-repin delta (SCHEMA.md reason table ``sweep_executed_carrier``):
    only the two module-level identity-pin assignments (``None`` until the M3
    follow-up commit lands them) may differ, and the pin-line structure must
    match. Any other carrier change rejects fail-closed."""
    proof = record['executed_carrier']
    require(isinstance(proof, dict) and set(proof) == {'path', 'sha256'}, 'sweep_proof_shape')
    _path_shape(proof['path'])
    require(proof['path'] == CARRIER_PATH, 'sweep_proof_shape')
    _digest_shape(proof['sha256'])
    entry = _tree(repo, record['foundation']).get(CARRIER_PATH)
    require(entry is not None and entry['mode'] == '100644' and entry['type'] == 'blob'
            and _sha256(git(repo, 'cat-file', 'blob', entry['oid'])) == proof['sha256'],
            'sweep_executed_carrier')
    carrier = repo / CARRIER_PATH
    require(carrier.is_file(), 'sweep_executed_carrier')
    base_rest, base_pins = _split_identity_pins(git(repo, 'cat-file', 'blob', entry['oid']))
    work_rest, work_pins = _split_identity_pins(carrier.read_bytes())
    require(base_rest == work_rest and len(base_pins) == len(work_pins),
            'sweep_executed_carrier')


def _check_archive(repo, record):
    """A3: F54 archive digest pinned in the record, equal to the production pin,
    and byte-stable at HEAD. Returns the committed archive bytes at HEAD."""
    import f13_production_source as production
    proof = record['archive']
    require(isinstance(proof, dict) and set(proof) == {'path', 'sha256'}, 'sweep_proof_shape')
    _path_shape(proof['path'])
    require(proof['path'] == production.ARCHIVE_PATH, 'sweep_proof_shape')
    _digest_shape(proof['sha256'])
    require(production.ARCHIVE_SHA == proof['sha256'], 'sweep_archive')
    entry = _tree(repo, 'HEAD').get(production.ARCHIVE_PATH)
    require(entry is not None and entry['mode'] == '100644' and entry['type'] == 'blob',
            'sweep_archive')
    raw = git(repo, 'cat-file', 'blob', entry['oid'])
    require(_sha256(raw) == proof['sha256'], 'sweep_archive')
    return raw


def _transport_selection(archive_raw):
    """The transport-manifest unit selection the closure must equal (SCHEMA
    unit_closure: the same selection f13_production_source.materialize consumes)."""
    try:
        with zipfile.ZipFile(io.BytesIO(archive_raw)) as archive:
            manifest = release.read_json(archive.read(TRANSPORT_MANIFEST_NAME))
    except (KeyError, zipfile.BadZipFile, ValueError) as exc:
        raise Rejected('sweep_unit_closure') from exc
    rows = [item for item in manifest['logical_files']
            if isinstance(item.get('logical_path'), str)
            and item['logical_path'].startswith(TRANSPORT_PREFIXES)]
    return sorted((dict(logical_path=item['logical_path'], bytes=item['bytes'],
                        sha256=item['sha256']) for item in rows),
                  key=lambda item: item['logical_path'])


def _check_closure(repo, record, archive_raw):
    """A4: unit-closure manifest equals the archive transport-manifest selection."""
    raw = _resolve_proof(repo, SWEEP_RECORD_COMMIT, record['unit_closure'], CLOSURE_PATH)
    manifest = release.read_json(raw)
    require(isinstance(manifest, dict) and set(manifest) == {'version', 'archive', 'members'},
            'sweep_unit_closure')
    require(manifest['version'] == CLOSURE_VERSION, 'sweep_unit_closure')
    require(manifest['archive'] == record['archive'], 'sweep_unit_closure')
    members = manifest['members']
    require(isinstance(members, list), 'sweep_unit_closure')
    names = []
    for member in members:
        require(isinstance(member, dict)
                and set(member) == {'logical_path', 'bytes', 'sha256'}, 'sweep_unit_closure')
        require(isinstance(member['logical_path'], str) and member['logical_path'],
                'sweep_unit_closure')
        require(isinstance(member['bytes'], int) and not isinstance(member['bytes'], bool),
                'sweep_unit_closure')
        _digest_shape(member['sha256'])
        names.append(member['logical_path'])
    require(names == sorted(set(names)), 'sweep_unit_closure')
    require(members == _transport_selection(archive_raw), 'sweep_unit_closure')


def _load_catalog(repo, record):
    """A4: reviewed-catalog proof + file shape (SCHEMA reviewed_catalog).

    Returns the entries list. A guarded path owned by two entries is owner
    ambiguity (``sweep_catalog_owner``); ordering/key-set failures reject with
    ``sweep_catalog_shape``."""
    raw = _resolve_proof(repo, SWEEP_RECORD_COMMIT, record['reviewed_catalog'], CATALOG_PATH)
    catalog = release.read_json(raw)
    require(isinstance(catalog, dict) and set(catalog) == {'version', 'entries'}
            and catalog['version'] == CATALOG_VERSION, 'sweep_catalog_shape')
    entries = catalog['entries']
    require(isinstance(entries, list), 'sweep_catalog_shape')
    commits, seen = [], set()
    for entry in entries:
        require(isinstance(entry, dict) and set(entry) == {'commit', 'paths'},
                'sweep_catalog_shape')
        _oid_shape(entry['commit'])
        commits.append(entry['commit'])
        rows = entry['paths']
        require(isinstance(rows, list), 'sweep_catalog_shape')
        paths = []
        for row in rows:
            require(isinstance(row, dict) and set(row) == set(CATALOG_ROW_KEYS),
                    'sweep_catalog_shape')
            _path_shape(row['path'])
            _oid_shape(row['blob'])
            _digest_shape(row['sha256'])
            _oid_shape(row['owner'])
            paths.append(row['path'])
            require(row['path'] not in seen, 'sweep_catalog_owner')
            seen.add(row['path'])
        require(paths == sorted(set(paths)), 'sweep_catalog_shape')
    require(commits == sorted(set(commits)), 'sweep_catalog_shape')
    return entries


def _check_guarded_drift(repo, record, entries):
    """A4: the guarded surface at HEAD equals the record manifest modulo catalog
    admissions (SCHEMA guarded_paths runtime obligation / D3).

    Returns ``(drifted, admitted)``: the set of drifted guarded paths and the
    admitting catalog entry (or ``None`` when nothing drifted). An admission
    requires the entry paths set to equal the drifted set exactly, the entry
    commit to be an ancestor of HEAD, and every row's blob/sha256 to verify
    against that commit's tree and against HEAD itself (fail-closed re-anchor
    semantics, mirroring the predecessor reviewed-catalog pattern)."""
    head = _tree(repo, 'HEAD')
    drifted = set()
    for row in record['guarded_paths']:
        entry = head.get(row['path'])
        if (entry is None or entry['mode'] != '100644' or entry['type'] != 'blob'
                or entry['oid'] != row['blob']):
            drifted.add(row['path'])
    if not drifted:
        return set(), None
    admitted = None
    for entry in entries:
        if {row['path'] for row in entry['paths']} == drifted:
            admitted = entry
            break
    require(admitted is not None, 'sweep_guarded_drift')
    _ancestor(repo, admitted['commit'], 'HEAD', 'sweep_guarded_drift')
    tree = _tree(repo, admitted['commit'])
    for row in admitted['paths']:
        entry = tree.get(row['path'])
        require(entry is not None and entry['mode'] == '100644' and entry['type'] == 'blob'
                and entry['oid'] == row['blob'], 'sweep_guarded_drift')
        require(_sha256(git(repo, 'cat-file', 'blob', row['blob'])) == row['sha256'],
                'sweep_guarded_drift')
        actual = head.get(row['path'])
        require(actual is not None and actual['mode'] == '100644'
                and actual['type'] == 'blob' and actual['oid'] == row['blob'],
                'sweep_guarded_drift')
    return drifted, admitted


def _check_protected(repo, record):
    """A4: protected artifacts byte-stable from foundation to HEAD (SCHEMA
    protected_artifacts); a wrong manifest or drift rejects fail-closed."""
    rows = record['protected_artifacts']
    require(isinstance(rows, list), 'sweep_record_shape')
    foundation = _tree(repo, record['foundation'])
    head = _tree(repo, 'HEAD')
    for row in rows:
        require(isinstance(row, dict) and set(row) == set(PROTECTED_ROW_KEYS),
                'sweep_proof_shape')
        _path_shape(row['path'])
        _digest_shape(row['sha256'])
        base = foundation.get(row['path'])
        require(base is not None and base['mode'] == '100644' and base['type'] == 'blob'
                and _sha256(git(repo, 'cat-file', 'blob', base['oid'])) == row['sha256'],
                'sweep_protected_drift')
        require(head.get(row['path']) == base, 'sweep_protected_drift')


def _check_source_review(repo, record):
    """A4: independent-review artifact (SCHEMA source_review, c79/R6).

    Content failures reject with ``sweep_proof_shape``; a flipped review flag
    rejects with ``sweep_false_flags`` (module docstring reason mapping)."""
    raw = _resolve_proof(repo, SWEEP_RECORD_COMMIT, record['source_review'], REVIEW_PATH)
    review = release.read_json(raw)
    require(isinstance(review, dict) and set(review) == set(REVIEW_KEYS), 'sweep_proof_shape')
    require(review['type'] == SOURCE_REVIEW_TYPE, 'sweep_proof_shape')
    require(review['status'] == STATUS, 'sweep_proof_shape')
    require(review['foundation'] == record['foundation']
            and review['foundation_tree'] == record['foundation_tree'], 'sweep_proof_shape')
    predecessor = record['predecessor']
    expected = predecessor.get('record') if isinstance(predecessor, dict) else None
    require(review['predecessor_record'] == expected, 'sweep_proof_shape')
    require(review['unit_closure_sha256'] == record['unit_closure']['sha256']
            and review['archive_sha256'] == record['archive']['sha256']
            and review['executed_carrier_sha256'] == record['executed_carrier']['sha256']
            and review['reviewed_catalog_sha256'] == record['reviewed_catalog']['sha256'],
            'sweep_proof_shape')
    require(all(review[flag] is False for flag in current.FALSE_FLAGS), 'sweep_false_flags')
    require(isinstance(review['reviewer'], str) and review['reviewer'].strip(),
            'sweep_proof_shape')
    limitations = review['limitations']
    require(isinstance(limitations, list) and limitations
            and all(isinstance(item, str) and item.strip() for item in limitations),
            'sweep_proof_shape')


def _check_owner_uniqueness(repo, record, drifted, admitted):
    """A5: the effective owner of every guarded path (the record owner, or the
    admitted catalog entry's owner for reviewed drift) exists and is an
    ancestor of HEAD; any ambiguity fails closed (SCHEMA owner_map runtime
    recheck / proof obligation 5)."""
    rows = {row['path']: row for row in admitted['paths']} if admitted is not None else {}
    for row in record['guarded_paths']:
        path = row['path']
        owner = rows[path]['owner'] if path in drifted else record['owner_map'][path]
        present = subprocess.run(['git', '--no-replace-objects', '-C', str(repo), 'rev-parse',
                                  '--verify', '--quiet', owner + '^{commit}'],
                                 capture_output=True, check=False)
        require(present.returncode == 0, 'duplicate_guarded_owner')
        _ancestor(repo, owner, 'HEAD', 'duplicate_guarded_owner')


def applicable(repo, revision='HEAD'):
    """A7 routing pre-check: the sweep path applies only when the pinned record
    exists in the repository and is an ancestor of ``revision``. Pre-M3 (pins
    ``None``) the path never applies. Plumbing anomalies reject fail-closed with
    ``sweep_record_missing`` (mirrors ``f13_current_source.applicable``)."""
    if SWEEP_RECORD_COMMIT is None or SWEEP_RECORD_SHA256 is None:
        return False
    _oid_shape(SWEEP_RECORD_COMMIT)
    present = subprocess.run(['git', '--no-replace-objects', '-C', str(repo), 'rev-parse',
                              '--verify', '--quiet', SWEEP_RECORD_COMMIT + '^{commit}'],
                             capture_output=True, check=False)
    require(present.returncode in (0, 1), 'sweep_record_missing')
    if present.returncode == 1:
        return False
    result = subprocess.run(['git', '--no-replace-objects', '-C', str(repo), 'merge-base',
                             '--is-ancestor', SWEEP_RECORD_COMMIT, revision],
                            capture_output=True, check=False)
    require(result.returncode in (0, 1), 'sweep_record_missing')
    return result.returncode == 0


def qualify(repo, event, ref, event_sha):
    """The sweep-anchor qualification entry point (M2 Scope A, A1-A7)."""
    repo = Path(repo).resolve()
    check_event(repo, event, ref, event_sha)
    record = load_record(repo)
    _check_foundation(repo, record)
    _check_record_commit(repo, record)
    _check_predecessor(repo, record)
    _check_guarded_manifest(repo, record)
    _check_owner_map(record)
    _check_executed_carrier(repo, record)
    archive_raw = _check_archive(repo, record)
    entries = _load_catalog(repo, record)
    drifted, admitted = _check_guarded_drift(repo, record, entries)
    _check_protected(repo, record)
    _check_closure(repo, record, archive_raw)
    _check_source_review(repo, record)
    _check_owner_uniqueness(repo, record, drifted, admitted)
    return dict(type=VERSION, record=SWEEP_RECORD_COMMIT, record_sha256=SWEEP_RECORD_SHA256,
                foundation=record['foundation'], foundation_tree=record['foundation_tree'],
                event=dict(name=event, ref=ref, sha=event_sha),
                false_flags={flag: False for flag in FALSE_FLAGS})


def main():
    """CLI entry mirroring ``f13_native_p3_authority.main``: exit 0 with the
    binding JSON at ``--output``; exit 1 with ``F13 sweep-anchor rejected:
    <reason>`` on stderr. The repo must be the actual repository root."""
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('repo', 'event', 'ref', 'event-sha'):
        parser.add_argument('--' + key, required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    try:
        require(Path(args.repo).resolve() == ROOT.resolve(), 'sweep_actual_root')
        binding = qualify(args.repo, args.event, args.ref, args.event_sha)
        Path(args.output).write_text(json.dumps(binding, sort_keys=True) + '\n')
    except (Rejected, ValueError, KeyError, TypeError, OSError) as exc:
        print('F13 sweep-anchor rejected: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
