"""Strict loader for the STAGING baseline manifest (schema v1).

The manifest is the declarative DATA half of the re-architected staging
baseline (workload inventory, pins, rosters, identities, contract digests,
waivers, revision lineage). This module only parses and validates structure;
live comparison, drift detection and waiver semantics are engine work (M2+).

Contract highlights (encoded by loader_test.py):
- ``load_manifest(path)`` raises ONLY :class:`ManifestError` for any invalid
  input; each error carries a stable snake_case ``.reason`` token.
- Every mapping has an EXACT key set (missing -> ``missing_field``, extra ->
  ``unknown_field``).
- Python ``bool`` is never accepted where an ``int`` is required.
- Duplicate mapping keys anywhere are rejected (PyYAML's ``safe_load`` is
  silent about them, so a custom constructor detects them).
- Only ``yaml.safe_load`` semantics: unsafe constructor tags are rejected
  and never constructed.
- Returned manifests are deep copies; mutating one never affects another.
"""

import collections.abc
import copy
import datetime
import re
from pathlib import Path, PurePosixPath

import yaml

SCHEMA = 'voice-staging-baseline-manifest-v1'

NAMESPACE = 'voice-staging'
MARKER_NAME = 'voice-nats-generation'

WORKLOAD_KINDS = frozenset({'Deployment', 'StatefulSet', 'DaemonSet'})
WORKLOAD_CLASSES = frozenset({'cohort', 'successor', 'infra', 'ignored'})
FS_GROUP_POLICIES = frozenset(
    {'OnRootMismatch', 'Always', 'WaitForFirstConsumer'})

TOP_LEVEL_KEYS = frozenset({
    'schema', 'revision', 'supersedes', 'generated_from', 'namespace',
    'marker', 'workloads', 'image_roster', 'actor_roster', 'leaf_roster',
    'proof_requirements', 'migration', 'consumer_contract', 'hub',
    'evidence_policy', 'waivers', 'review',
})

_NAME_RE = re.compile(r'^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$')
_CONTAINER_DIGEST_RE = re.compile(r'^sha256:[0-9a-f]{64}$')
_HASH64_RE = re.compile(r'^[0-9a-f]{64}$')
_SHA40_RE = re.compile(r'^[0-9a-f]{40}$')
_TIMESTAMP_RE = re.compile(
    r'^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?'
    r'([Zz]|[+-]\d{2}:\d{2})$')


class ManifestError(Exception):
    """Validation failure carrying a stable snake_case reason token."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def load_manifest(path):
    """Load and strictly validate the manifest at ``path``.

    Returns the validated manifest as a fresh plain dict (deep copy).
    Raises :class:`ManifestError` — and nothing else — for any invalid input.
    """
    try:
        text = Path(path).read_text(encoding='utf-8')
    except (OSError, TypeError, ValueError) as exc:
        # UnicodeDecodeError is a ValueError; TypeError covers non-path
        # arguments. Any unreadable condition maps to the same token.
        raise ManifestError(
            'baseline_manifest_unreadable',
            f'manifest unreadable: {exc}',
        ) from exc
    try:
        document = yaml.load(text, Loader=_StrictSafeLoader)
    except ManifestError:
        raise
    except (yaml.YAMLError, ValueError, RecursionError) as exc:
        # PyYAML construction can raise bare ValueError (integer literals
        # over the 4300-digit conversion limit, out-of-range YAML-native
        # timestamps) and RecursionError on deeply nested documents; all
        # are invalid-manifest conditions, not crashes.
        raise ManifestError(
            'baseline_manifest_yaml_error',
            f'invalid YAML: {exc}',
        ) from exc
    _validate(document)
    try:
        return copy.deepcopy(document)
    except (ValueError, RecursionError) as exc:
        raise ManifestError(
            'baseline_manifest_yaml_error',
            f'manifest copy failed: {exc}',
        ) from exc


class _StrictSafeLoader(yaml.SafeLoader):
    """SafeLoader that rejects duplicate mapping keys."""


def _construct_mapping_unique(loader, node, deep=False):
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, collections.abc.Hashable):
            raise ManifestError(
                'baseline_manifest_yaml_error',
                f'unhashable mapping key: {key!r}',
            )
        if key in mapping:
            raise ManifestError(
                'baseline_manifest_duplicate_key',
                f'duplicate mapping key: {key!r}',
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_StrictSafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping_unique)


def _fail(reason, message):
    raise ManifestError(reason, message)


def _require_mapping(value, what):
    if not isinstance(value, dict):
        _fail('baseline_manifest_bad_type', f'{what}: expected mapping')
    return value


def _require_list(value, what):
    if not isinstance(value, list):
        _fail('baseline_manifest_bad_type', f'{what}: expected list')
    return value


def _check_keys(value, expected, what):
    keys = set(value)
    missing = expected - keys
    if missing:
        _fail(
            'baseline_manifest_missing_field',
            f'{what}: missing {sorted(missing)}',
        )
    extra = keys - expected
    if extra:
        _fail(
            'baseline_manifest_unknown_field',
            f'{what}: unknown {_render_unknown_keys(extra)}',
        )


def _render_unknown_keys(keys):
    rendered = sorted(
        key if isinstance(key, str) else f'<{type(key).__name__}>'
        for key in keys
    )
    return rendered


def _check_nonempty_str(value, what):
    if not isinstance(value, str):
        _fail('baseline_manifest_bad_type', f'{what}: expected string')
    if not value:
        _fail('baseline_manifest_empty', f'{what}: must not be empty')
    return value


def _check_int(value, what):
    """Int >= 0; bool is never an int; negative -> bad_choice."""
    if isinstance(value, bool) or not isinstance(value, int):
        _fail('baseline_manifest_bad_type', f'{what}: expected int')
    if value < 0:
        _fail('baseline_manifest_bad_choice', f'{what}: must be >= 0')
    return value


def _check_hash64(value, what):
    if not isinstance(value, str):
        _fail('baseline_manifest_bad_type', f'{what}: expected string')
    if not _HASH64_RE.fullmatch(value):
        _fail(
            'baseline_manifest_bad_hash',
            f'{what}: expected 64-char lowercase hex',
        )
    return value


def _check_sha40(value, what):
    if not isinstance(value, str):
        _fail('baseline_manifest_bad_type', f'{what}: expected string')
    if not _SHA40_RE.fullmatch(value):
        _fail(
            'baseline_manifest_bad_sha',
            f'{what}: expected 40-char lowercase hex',
        )
    return value


def _check_timestamp(value, what):
    """RFC3339 string (trailing Z/offset allowed); non-string -> bad_type.

    Note: YAML-native unquoted timestamps resolve to datetime objects and
    are therefore rejected as bad_type — manifests must quote timestamps.
    """
    if not isinstance(value, str):
        _fail('baseline_manifest_bad_type', f'{what}: expected string')
    if not _TIMESTAMP_RE.fullmatch(value):
        _fail('baseline_manifest_bad_timestamp', f'{what}: not RFC3339')
    try:
        datetime.datetime.fromisoformat(
            value.replace('Z', '+00:00').replace('z', '+00:00'))
    except ValueError as exc:
        raise ManifestError(
            'baseline_manifest_bad_timestamp',
            f'{what}: not RFC3339 ({exc})',
        ) from exc
    return value


def _check_revision(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        _fail('baseline_manifest_bad_lineage', f'revision: invalid {value!r}')
    return value


def _check_supersedes(value, revision):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        _fail('baseline_manifest_bad_lineage', f'supersedes: invalid {value!r}')
    if not 1 <= value < revision:
        _fail(
            'baseline_manifest_bad_lineage',
            f'supersedes: must satisfy 1 <= supersedes < revision ({value!r})',
        )
    return value


def _check_unique_str_list(value, what, *, allow_empty):
    if not isinstance(value, list):
        _fail('baseline_manifest_bad_type', f'{what}: expected list')
    if not value and not allow_empty:
        _fail('baseline_manifest_empty', f'{what}: must not be empty')
    seen = set()
    for index, entry in enumerate(value):
        entry_what = f'{what}[{index}]'
        _check_nonempty_str(entry, entry_what)
        if entry in seen:
            _fail(
                'baseline_manifest_duplicate_entry',
                f'{entry_what}: duplicate {entry!r}',
            )
        seen.add(entry)
    return value


def _check_evidence_name(name):
    if not isinstance(name, str):
        _fail('baseline_manifest_bad_type', 'retained file name: expected string')
    if not name:
        _fail('baseline_manifest_empty', 'retained file name: must not be empty')
    if (
        name in ('.', '..')
        or '/' in name
        or '\\' in name
        or PurePosixPath(name).is_absolute()
    ):
        _fail(
            'baseline_manifest_unsafe_path',
            f'retained file name: unsafe {name!r}',
        )
    return name


def _validate(document):
    if not isinstance(document, dict):
        _fail('baseline_manifest_not_object', 'manifest must be a mapping')
    _check_keys(document, TOP_LEVEL_KEYS, 'manifest')

    if document['schema'] != SCHEMA:
        _fail(
            'baseline_manifest_schema_unsupported',
            f"schema: expected {SCHEMA!r}",
        )
    revision = _check_revision(document['revision'])
    _check_supersedes(document['supersedes'], revision)
    _validate_generated_from(document['generated_from'])
    if document['namespace'] != NAMESPACE:
        _fail('baseline_manifest_namespace_mismatch', f'namespace: {document["namespace"]!r}')
    _validate_marker(document['marker'])
    _validate_workloads(document['workloads'])
    for field in ('image_roster', 'actor_roster', 'leaf_roster'):
        _check_unique_str_list(document[field], field, allow_empty=False)
    _validate_proof_requirements(document['proof_requirements'])
    _validate_migration(document['migration'])
    _validate_consumer_contract(document['consumer_contract'])
    _validate_hub(document['hub'])
    _validate_evidence_policy(document['evidence_policy'])
    _validate_waivers(document['waivers'])
    _validate_review(document['review'])


def _validate_generated_from(value):
    value = _require_mapping(value, 'generated_from')
    _check_keys(
        value,
        {'captured_at', 'capture_digest', 'source_sha', 'verifier_version'},
        'generated_from',
    )
    _check_timestamp(value['captured_at'], 'generated_from.captured_at')
    _check_hash64(value['capture_digest'], 'generated_from.capture_digest')
    _check_sha40(value['source_sha'], 'generated_from.source_sha')
    _check_nonempty_str(
        value['verifier_version'], 'generated_from.verifier_version')


def _validate_marker(value):
    value = _require_mapping(value, 'marker')
    _check_keys(value, {'name', 'uid', 'data'}, 'marker')
    if value['name'] != MARKER_NAME:
        _fail(
            'baseline_manifest_marker_name_mismatch',
            f'marker.name: expected {MARKER_NAME!r}',
        )
    _check_nonempty_str(value['uid'], 'marker.uid')
    data = _require_mapping(value['data'], 'marker.data')
    _check_keys(
        data,
        {'knownRolloutOperation', 'generation', 'dataPVC'},
        'marker.data',
    )
    for field in ('knownRolloutOperation', 'generation', 'dataPVC'):
        _check_nonempty_str(data[field], f'marker.data.{field}')


def _validate_workloads(value):
    value = _require_list(value, 'workloads')
    if not value:
        _fail('baseline_manifest_empty', 'workloads: must not be empty')
    seen_names = set()
    for index, workload in enumerate(value):
        what = f'workloads[{index}]'
        workload = _require_mapping(workload, what)
        _check_keys(
            workload,
            {'name', 'kind', 'class', 'lifecycle', 'uid', 'containers', 'pvc'},
            what,
        )
        name = _check_workload_name(workload['name'], what)
        if name in seen_names:
            _fail(
                'baseline_manifest_duplicate_name',
                f'{what}: duplicate workload name {name!r}',
            )
        seen_names.add(name)
        if workload['kind'] not in WORKLOAD_KINDS:
            _fail(
                'baseline_manifest_bad_choice',
                f'{what}.kind: {workload["kind"]!r}',
            )
        if workload['class'] not in WORKLOAD_CLASSES:
            _fail(
                'baseline_manifest_bad_choice',
                f'{what}.class: {workload["class"]!r}',
            )
        _validate_lifecycle(workload['lifecycle'], what)
        _check_nonempty_str(workload['uid'], f'{what}.uid')
        _validate_containers(workload['containers'], what)
        _validate_pvc(workload['pvc'], what)


def _check_workload_name(value, what):
    if not isinstance(value, str):
        _fail('baseline_manifest_bad_type', f'{what}.name: expected string')
    if not _NAME_RE.fullmatch(value):
        _fail(
            'baseline_manifest_bad_type',
            f'{what}.name: not a valid Kubernetes object name',
        )
    return value


def _validate_lifecycle(value, what):
    value = _require_mapping(value, f'{what}.lifecycle')
    _check_keys(
        value, {'ceremony_replicas', 'steady_replicas'}, f'{what}.lifecycle')
    _check_int(value['ceremony_replicas'], f'{what}.lifecycle.ceremony_replicas')
    _check_int(value['steady_replicas'], f'{what}.lifecycle.steady_replicas')


def _validate_containers(value, what):
    value = _require_list(value, f'{what}.containers')
    if not value:
        _fail(
            'baseline_manifest_empty',
            f'{what}.containers: must not be empty',
        )
    seen_names = set()
    for index, container in enumerate(value):
        cwhat = f'{what}.containers[{index}]'
        container = _require_mapping(container, cwhat)
        _check_keys(container, {'name', 'image', 'digest'}, cwhat)
        name = _check_nonempty_str(container['name'], f'{cwhat}.name')
        if name in seen_names:
            _fail(
                'baseline_manifest_duplicate_name',
                f'{cwhat}: duplicate container name {name!r}',
            )
        seen_names.add(name)
        _check_nonempty_str(container['image'], f'{cwhat}.image')
        digest = container['digest']
        if not isinstance(digest, str):
            _fail('baseline_manifest_bad_type', f'{cwhat}.digest: expected string')
        if not _CONTAINER_DIGEST_RE.fullmatch(digest):
            _fail(
                'baseline_manifest_bad_digest',
                f'{cwhat}.digest: expected sha256:<64 lowercase hex>',
            )


def _validate_pvc(value, what):
    if value is None:
        return None
    value = _require_mapping(value, f'{what}.pvc')
    _check_keys(value, {'name', 'uid', 'claimName'}, f'{what}.pvc')
    for field in ('name', 'uid', 'claimName'):
        _check_nonempty_str(value[field], f'{what}.pvc.{field}')


def _validate_proof_requirements(value):
    value = _require_mapping(value, 'proof_requirements')
    for key, requirements in value.items():
        key_what = f'proof_requirements[{key!r}]'
        if not isinstance(key, str):
            _fail(
                'baseline_manifest_bad_type',
                'proof_requirements: keys must be strings',
            )
        requirements = _require_list(requirements, key_what)
        for index, requirement in enumerate(requirements):
            _check_nonempty_str(
                requirement, f'{key_what}[{index}]')


def _validate_migration(value):
    value = _require_mapping(value, 'migration')
    _check_keys(value, {'databases', 'jobs'}, 'migration')
    _check_unique_str_list(
        value['databases'], 'migration.databases', allow_empty=False)
    jobs = _require_list(value['jobs'], 'migration.jobs')
    for index, job in enumerate(jobs):
        jwhat = f'migration.jobs[{index}]'
        job = _require_mapping(job, jwhat)
        _check_keys(job, {'name', 'database', 'files_hash'}, jwhat)
        _check_nonempty_str(job['name'], f'{jwhat}.name')
        _check_nonempty_str(job['database'], f'{jwhat}.database')
        _check_hash64(job['files_hash'], f'{jwhat}.files_hash')


def _validate_consumer_contract(value):
    value = _require_mapping(value, 'consumer_contract')
    _check_keys(
        value,
        {'digest', 'streams_subjects_durables', 'additive_rule'},
        'consumer_contract',
    )
    _check_hash64(value['digest'], 'consumer_contract.digest')
    streams = _require_mapping(
        value['streams_subjects_durables'],
        'consumer_contract.streams_subjects_durables',
    )
    if not streams:
        _fail(
            'baseline_manifest_empty',
            'consumer_contract.streams_subjects_durables: must not be empty',
        )
    for stream, durables in streams.items():
        if not isinstance(durables, dict):
            _fail(
                'baseline_manifest_bad_type',
                f'consumer_contract.streams_subjects_durables[{stream!r}]: '
                'expected mapping',
            )
    _check_nonempty_str(
        value['additive_rule'], 'consumer_contract.additive_rule')


def _validate_hub(value):
    value = _require_mapping(value, 'hub')
    _check_keys(value, {'name', 'claim', 'pv', 'security'}, 'hub')
    for field in ('name', 'claim', 'pv'):
        _check_nonempty_str(value[field], f'hub.{field}')
    security = _require_mapping(value['security'], 'hub.security')
    _check_keys(
        security,
        {'fsGroup', 'fsGroupChangePolicy', 'runAsUser', 'runAsGroup',
         'runAsNonRoot'},
        'hub.security',
    )
    _check_int(security['fsGroup'], 'hub.security.fsGroup')
    if security['fsGroupChangePolicy'] not in FS_GROUP_POLICIES:
        _fail(
            'baseline_manifest_bad_choice',
            f'hub.security.fsGroupChangePolicy: {security["fsGroupChangePolicy"]!r}',
        )
    _check_int(security['runAsUser'], 'hub.security.runAsUser')
    _check_int(security['runAsGroup'], 'hub.security.runAsGroup')
    if not isinstance(security['runAsNonRoot'], bool):
        _fail(
            'baseline_manifest_bad_type',
            'hub.security.runAsNonRoot: expected bool',
        )


def _validate_evidence_policy(value):
    value = _require_mapping(value, 'evidence_policy')
    _check_keys(value, {'retained_files'}, 'evidence_policy')
    retained = _require_mapping(
        value['retained_files'], 'evidence_policy.retained_files')
    for name, entry in retained.items():
        _check_evidence_name(name)
        entry = _require_mapping(
            entry, f'evidence_policy.retained_files[{name!r}]')
        _check_keys(entry, {'sha256', 'bytes'},
                    f'evidence_policy.retained_files[{name!r}]')
        _check_hash64(entry['sha256'],
                      f'evidence_policy.retained_files[{name!r}].sha256')
        _check_int(entry['bytes'],
                   f'evidence_policy.retained_files[{name!r}].bytes')


def _validate_waivers(value):
    value = _require_list(value, 'waivers')
    for index, waiver in enumerate(value):
        wwhat = f'waivers[{index}]'
        waiver = _require_mapping(waiver, wwhat)
        _check_keys(
            waiver,
            {'subject', 'field_path', 'digest', 'expiry', 'signer'},
            wwhat,
        )
        for field in ('subject', 'field_path', 'signer'):
            _check_nonempty_str(waiver[field], f'{wwhat}.{field}')
        _check_hash64(waiver['digest'], f'{wwhat}.digest')
        _check_timestamp(waiver['expiry'], f'{wwhat}.expiry')


def _validate_review(value):
    value = _require_mapping(value, 'review')
    _check_keys(
        value, {'reviewer', 'evidence', 'gis_provenance_ref'}, 'review')
    for field in ('reviewer', 'evidence', 'gis_provenance_ref'):
        _check_nonempty_str(value[field], f'review.{field}')
