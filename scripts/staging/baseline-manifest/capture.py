"""M7 re-baseline capture tooling — PURE module (no cluster I/O).

Consumes an in-memory *capture document* assembled by the caller from raw
read-only ``kubectl get -o json`` output and produces:

- the engine **snapshot** (``drift.verify`` input contract),
- the **candidate manifest v1** (loader-valid; ``waivers: []`` — the M6
  consume-on-rebaseline handoff),
- a deterministic **diff** of the candidate against a reference manifest
  (``None`` → first-run mode: every top-level field marked added).

Design decisions D-M7-1..13 live in
``.agent/execplans/EXECPLAN_stg_baseline_rearchitecture_20261216.md``
("M7 implementation plan"). Key points:

- NO subprocess, kubectl, network, or frozen-path imports; classification
  comes from the caller's ``baseline`` data record and is fail-closed (the
  tool never guesses a class).
- Marker projection: the live ConfigMap carries extra data keys; the engine
  contract keeps exactly ``{knownRolloutOperation, generation, dataPVC}``.
- Image normalization handles the three live forms: digest-only, tag+digest
  (tag stripped — ``drift._split_image`` rejects a tag before ``@``), and
  tag-only (digest resolved by the caller via ``resolved_images``; never
  fabricated here).
- StatefulSet PVC resolution uses the ``{vct}-{sts}-0`` naming convention
  (live PVCs carry no ownerReferences).
- The hub Deployment is live state: it appears in the SNAPSHOT but is
  custody, never a manifest workload (drift exempts it via ``hub.name``).

Everything is deterministic and side-effect free: identical inputs yield
identical outputs and inputs are never mutated.
"""

import copy
import hashlib
import json
import re

import archive
import loader

CAPTURE_VERIFIER_VERSION = '0.1.0'

_MARKER_DATA_KEYS = ('knownRolloutOperation', 'generation', 'dataPVC')

_DOC_KEYS = frozenset({
    'namespace', 'marker', 'deployments', 'statefulsets', 'pvcs',
    'resolved_images'})

_BASELINE_REQUIRED_KEYS = frozenset({
    'cohort', 'successor', 'infra', 'hub', 'image_roster', 'actor_roster',
    'leaf_roster', 'proof_requirements', 'migration', 'consumer_contract',
    'evidence_policy', 'review', 'revision', 'supersedes'})
_BASELINE_OPTIONAL_KEYS = frozenset({
    'lifecycle_overrides', 'expected_image_roster_size'})

_CLASS_KEYS = ('cohort', 'successor', 'infra')

_LIFECYCLE_DEFAULTS = {
    'cohort': (0, 0),
    'successor': (1, 1),
    'infra': (1, 1),
}

_LIFECYCLE_KEYS = frozenset({'ceremony_replicas', 'steady_replicas'})

_SNAPSHOT_STATUS_FIELDS = ('updatedReplicas', 'readyReplicas',
                           'availableReplicas')

_DIGEST_MARKER = '@sha256:'
_HEX64_RE = re.compile(r'^[0-9a-f]{64}$')

# Canonical UTC stamp emitted by M7+ (the M6 expiry-dialect lesson:
# uppercase Z, no offsets, no lowercase form). The loader accepts a
# superset; the capture tool is deliberately stricter so candidate
# manifests always carry canonical timestamps. Digits are explicit
# [0-9] classes: unicode-digit forms are rejected HERE, not deferred to
# the loader gate (review round 2 N2).
_CANONICAL_TIMESTAMP_RE = re.compile(
    r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}'
    r'(\.[0-9]+)?Z$')


class CaptureError(Exception):
    """Capture failure carrying a stable snake_case reason token."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def _fail(reason, message):
    raise CaptureError(reason, message)


# ---------------------------------------------------------------------------
# Capture digest
# ---------------------------------------------------------------------------

def capture_digest(doc):
    """Return the sha256 hex digest of the canonical JSON of ``doc``.

    Canonical form: ``sort_keys=True, separators=(',', ':'),
    allow_nan=False`` (the rollout_census canonicalization precedent).
    """
    if not isinstance(doc, dict):
        _fail('capture_input_bad_type',
              'capture document: expected a mapping')
    try:
        encoded = json.dumps(doc, sort_keys=True, separators=(',', ':'),
                             allow_nan=False).encode('utf-8')
    except (TypeError, ValueError) as exc:
        _fail('capture_input_bad_type',
              f'capture document: not canonically JSON-serializable: {exc}')
    return hashlib.sha256(encoded).hexdigest()


# ---------------------------------------------------------------------------
# Image normalization (D-M7-4)
# ---------------------------------------------------------------------------

def _strip_tag(prefix):
    """Return ``prefix`` without a trailing ``:<tag>`` (registry:port kept)."""
    slash = prefix.rfind('/')
    colon = prefix.rfind(':')
    if colon > slash:
        return prefix[:colon]
    return prefix


def _normalize_image(image, resolved):
    """Return ``(ref_tag_free, digest_hex)`` for a container image string.

    Handles the three live forms:
    - ``<ref>@sha256:<hex>`` → pass through;
    - ``<ref>:<tag>@sha256:<hex>`` → tag stripped;
    - ``<ref>:<tag>`` → looked up in ``resolved`` (caller-supplied digests);
      unresolved → ``capture_unresolved_image``.
    Anything else → ``capture_input_bad_image``. The tool never fabricates a
    digest.
    """
    if not isinstance(image, str) or not image:
        _fail('capture_input_bad_image',
              f'container image: expected a non-empty string, got {image!r}')
    at = image.find(_DIGEST_MARKER)
    if at != -1:
        digest_hex = image[at + len(_DIGEST_MARKER):]
        if not _HEX64_RE.fullmatch(digest_hex):
            _fail('capture_input_bad_image',
                  f'container image {image!r}: malformed digest after '
                  f'{_DIGEST_MARKER!r}')
        ref = _strip_tag(image[:at])
        if not ref or '@' in ref:
            _fail('capture_input_bad_image',
                  f'container image {image!r}: malformed reference')
        return ref, digest_hex
    slash = image.rfind('/')
    colon = image.rfind(':')
    if colon > slash:
        if image in resolved:
            return _normalize_image(resolved[image], {})
        _fail('capture_unresolved_image',
              f'tag-only container image {image!r} has no resolved digest '
              f'in the capture document resolved_images')
    _fail('capture_input_bad_image',
          f'container image {image!r} is neither digest-pinned nor '
          f'tag-resolvable')


def _manifest_container(container):
    """Split a snapshot container ``{name, image}`` into the manifest shape
    ``{name, image: <ref>, digest: sha256:<hex>}``."""
    at = container['image'].find(_DIGEST_MARKER)
    return {
        'name': container['name'],
        'image': container['image'][:at],
        'digest': 'sha256:'
        + container['image'][at + len(_DIGEST_MARKER):],
    }


# ---------------------------------------------------------------------------
# Snapshot parsing (D-M7-2/3/5)
# ---------------------------------------------------------------------------

def _check_doc_keys(doc):
    keys = set(doc)
    missing = _DOC_KEYS - keys
    if missing:
        _fail('capture_input_missing',
              'capture document: missing key(s): ' + ', '.join(sorted(missing)))
    extra = keys - _DOC_KEYS
    if extra:
        _fail('capture_input_unknown',
              'capture document: unknown key(s): ' + ', '.join(sorted(extra)))


def _list_items(value, what):
    if not isinstance(value, dict):
        _fail('capture_input_bad_type',
              f'{what}: expected a kubectl List mapping')
    items = value.get('items')
    if not isinstance(items, list):
        _fail('capture_input_bad_type',
              f'{what}: expected a list under key items')
    return items


def _parse_marker(configmap):
    """Project the live marker ConfigMap onto the engine contract (D-M7-3)."""
    if not isinstance(configmap, dict):
        _fail('capture_input_bad_marker',
              'marker: expected the raw ConfigMap mapping')
    if configmap.get('kind') != 'ConfigMap':
        _fail('capture_input_bad_marker',
              'marker: expected the raw ConfigMap object (kind must be '
              f'"ConfigMap", got {configmap.get("kind")!r})')
    metadata = configmap.get('metadata')
    if not isinstance(metadata, dict):
        _fail('capture_input_bad_marker',
              'marker: expected metadata mapping')
    if metadata.get('name') != loader.MARKER_NAME:
        _fail('capture_input_bad_marker',
              f"marker: expected name {loader.MARKER_NAME!r}, got "
              f'{metadata.get("name")!r}')
    uid = metadata.get('uid')
    if not isinstance(uid, str) or not uid:
        _fail('capture_input_bad_marker', 'marker: metadata.uid must be a '
              'non-empty string')
    data = configmap.get('data')
    if not isinstance(data, dict):
        _fail('capture_input_bad_marker', 'marker: expected a data mapping')
    projected = {}
    for key in _MARKER_DATA_KEYS:
        value = data.get(key)
        if not isinstance(value, str) or not value:
            _fail('capture_input_bad_marker',
                  f'marker.data.{key}: expected a non-empty string')
        projected[key] = value
    return {'name': loader.MARKER_NAME, 'uid': uid, 'data': projected}


def _int_or_none(value, what):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) \
            or value < 0:
        _fail('capture_input_bad_workload',
              f'{what}: expected a non-negative integer or null, got '
              f'{value!r}')
    return value


def _resolve_sts_pvc(item, name, pvc_index):
    """Resolve the ordinal-0 volume claim by the live naming convention."""
    spec = item['spec']
    vcts = spec.get('volumeClaimTemplates')
    if vcts is None:
        vcts = []
    if not isinstance(vcts, list):
        _fail('capture_input_bad_workload',
              f'{name}: volumeClaimTemplates must be a list')
    if not vcts:
        return None
    if len(vcts) != 1:
        _fail('capture_input_ambiguous_pvc',
              f'{name}: {len(vcts)} volumeClaimTemplates cannot resolve a '
              f'unique PVC')
    vct = vcts[0]
    vct_metadata = vct.get('metadata') if isinstance(vct, dict) else None
    vct_name = (vct_metadata.get('name')
                if isinstance(vct_metadata, dict) else None)
    if not isinstance(vct_name, str) or not vct_name:
        _fail('capture_input_bad_workload',
              f'{name}: volumeClaimTemplates[0] must carry metadata.name')
    pvc_name = f'{vct_name}-{name}-0'
    pvc = pvc_index.get(pvc_name)
    if pvc is None:
        _fail('capture_pvc_missing',
              f'{name}: PVC {pvc_name!r} not found in the capture document')
    metadata = pvc.get('metadata') if isinstance(pvc, dict) else None
    uid = metadata.get('uid') if isinstance(metadata, dict) else None
    status = pvc.get('status') if isinstance(pvc, dict) else None
    phase = status.get('phase') if isinstance(status, dict) else None
    if (not isinstance(uid, str) or not uid
            or phase != 'Bound'):
        _fail('capture_pvc_missing',
              f'{name}: PVC {pvc_name!r} is not a Bound PVC with a uid')
    return {'name': pvc_name, 'uid': uid, 'claimName': pvc_name}


def _parse_workload(item, kind, doc, pvc_index):
    if not isinstance(item, dict):
        _fail('capture_input_bad_type',
              f'{kind} item: expected a mapping')
    if item.get('kind') != kind:
        _fail('capture_input_bad_workload',
              f'{kind} list: an item carries kind='
              f'{item.get("kind")!r}; expected {kind!r} (the kind is '
              'pinned by the list position, never by the item itself)')
    metadata = item.get('metadata')
    if not isinstance(metadata, dict):
        _fail('capture_input_bad_workload',
              f'{kind} item: expected metadata mapping')
    name = metadata.get('name')
    if not isinstance(name, str) or not name:
        _fail('capture_input_bad_workload',
              f'{kind} item: metadata.name must be a non-empty string')
    uid = metadata.get('uid')
    if not isinstance(uid, str) or not uid:
        _fail('capture_input_bad_workload',
              f'{name}: metadata.uid must be a non-empty string')
    spec = item.get('spec')
    if not isinstance(spec, dict):
        _fail('capture_input_bad_workload',
              f'{name}: expected spec mapping')
    replicas = spec.get('replicas')
    if isinstance(replicas, bool) or not isinstance(replicas, int) \
            or replicas < 0:
        _fail('capture_input_bad_replicas',
              f'{name}: spec.replicas must be an explicit non-negative '
              f'integer, got {replicas!r}')
    generation = _int_or_none(
        metadata.get('generation'), f'{name}: metadata.generation')
    status = item.get('status')
    if not isinstance(status, dict):
        status = {}
    observed_generation = _int_or_none(
        status.get('observedGeneration'), f'{name}: observedGeneration')
    status_fields = {}
    for field in _SNAPSHOT_STATUS_FIELDS:
        status_fields[field] = _int_or_none(
            status.get(field), f'{name}: {field}')

    template = spec.get('template')
    if not isinstance(template, dict):
        _fail('capture_input_bad_workload',
              f'{name}: expected spec.template mapping')
    pod_spec = template.get('spec')
    if not isinstance(pod_spec, dict):
        _fail('capture_input_bad_workload',
              f'{name}: expected spec.template.spec mapping')
    raw_containers = pod_spec.get('containers')
    if not isinstance(raw_containers, list) or not raw_containers:
        _fail('capture_input_bad_workload',
              f'{name}: expected a non-empty containers list')
    resolved = doc['resolved_images']
    containers = []
    seen_names = set()
    for container in raw_containers:
        if not isinstance(container, dict):
            _fail('capture_input_bad_workload',
                  f'{name}: container entries must be mappings')
        container_name = container.get('name')
        if not isinstance(container_name, str) or not container_name:
            _fail('capture_input_bad_workload',
                  f'{name}: container name must be a non-empty string')
        if container_name in seen_names:
            _fail('capture_input_duplicate_container',
                  f'{name}: duplicate container name {container_name!r}')
        seen_names.add(container_name)
        ref, digest_hex = _normalize_image(
            container.get('image'), resolved)
        containers.append({
            'name': container_name,
            'image': f'{ref}{_DIGEST_MARKER}{digest_hex}',
        })

    pvc = None
    if kind == 'StatefulSet':
        pvc = _resolve_sts_pvc(item, name, pvc_index)

    entry = {
        'kind': kind,
        'name': name,
        'uid': uid,
        'replicas': replicas,
        'generation': generation,
        'observedGeneration': observed_generation,
    }
    entry.update(status_fields)
    entry['containers'] = containers
    entry['pvc'] = pvc
    return entry


def parse_snapshot(doc):
    """Parse the capture document into the engine snapshot contract.

    Returns ``{namespace, marker, workloads}`` with workloads sorted by
    (kind, name). Raises only :class:`CaptureError`.
    """
    if not isinstance(doc, dict):
        _fail('capture_input_bad_type',
              'capture document: expected a mapping')
    _check_doc_keys(doc)
    if doc['namespace'] != loader.NAMESPACE:
        _fail('capture_input_namespace_mismatch',
              f"namespace: expected {loader.NAMESPACE!r}, got "
              f'{doc["namespace"]!r}')
    if not isinstance(doc['resolved_images'], dict):
        _fail('capture_input_bad_type',
              'resolved_images: expected a mapping')

    marker = _parse_marker(doc['marker'])

    pvc_items = _list_items(doc['pvcs'], 'pvcs')
    pvc_index = {}
    for pvc in pvc_items:
        metadata = pvc.get('metadata') if isinstance(pvc, dict) else None
        pvc_name = (metadata.get('name')
                    if isinstance(metadata, dict) else None)
        if not isinstance(pvc_name, str) or not pvc_name:
            _fail('capture_input_bad_type',
                  'pvcs: every item must carry metadata.name')
        if pvc_name in pvc_index:
            _fail('capture_input_duplicate_pvc',
                  f'pvcs: duplicate PVC name {pvc_name!r}')
        pvc_index[pvc_name] = pvc

    workloads = []
    seen_workloads = set()
    for item in _list_items(doc['deployments'], 'deployments'):
        entry = _parse_workload(item, 'Deployment', doc, pvc_index)
        key = (entry['kind'], entry['name'])
        if key in seen_workloads:
            _fail('capture_input_duplicate_workload',
                  f'deployments: duplicate workload {entry["name"]!r}')
        seen_workloads.add(key)
        workloads.append(entry)
    for item in _list_items(doc['statefulsets'], 'statefulsets'):
        entry = _parse_workload(item, 'StatefulSet', doc, pvc_index)
        key = (entry['kind'], entry['name'])
        if key in seen_workloads:
            _fail('capture_input_duplicate_workload',
                  f'statefulsets: duplicate workload {entry["name"]!r}')
        seen_workloads.add(key)
        workloads.append(entry)
    workloads.sort(key=lambda entry: (entry['kind'], entry['name']))

    return {'namespace': loader.NAMESPACE, 'marker': marker,
            'workloads': workloads}


# ---------------------------------------------------------------------------
# Candidate manifest (D-M7-6..11)
# ---------------------------------------------------------------------------

def _validate_baseline(baseline):
    if not isinstance(baseline, dict):
        _fail('capture_input_bad_baseline',
              'baseline: expected a mapping')
    keys = set(baseline)
    missing = _BASELINE_REQUIRED_KEYS - keys
    if missing:
        _fail('capture_input_bad_baseline',
              'baseline: missing key(s): ' + ', '.join(sorted(missing)))
    extra = keys - _BASELINE_REQUIRED_KEYS - _BASELINE_OPTIONAL_KEYS
    if extra:
        _fail('capture_input_bad_baseline',
              'baseline: unknown key(s): ' + ', '.join(sorted(extra)))

    classified = {}
    for class_key in _CLASS_KEYS:
        value = baseline[class_key]
        if not isinstance(value, list):
            _fail('capture_input_bad_baseline',
                  f'baseline.{class_key}: expected a list')
        seen = set()
        for name in value:
            if not isinstance(name, str) or not name:
                _fail('capture_input_bad_baseline',
                      f'baseline.{class_key}: every entry must be a '
                      'non-empty string')
            if name in seen:
                _fail('capture_input_bad_baseline',
                      f'baseline.{class_key}: duplicate entry {name!r}')
            if name in classified:
                _fail('capture_input_bad_baseline',
                      f'baseline: {name!r} appears in both '
                      f'{classified[name]!r} and {class_key!r}')
            seen.add(name)
            classified[name] = class_key

    for roster_key in ('image_roster', 'actor_roster', 'leaf_roster'):
        value = baseline[roster_key]
        if not isinstance(value, list):
            _fail('capture_input_bad_baseline',
                  f'baseline.{roster_key}: expected a list')
        for entry in value:
            if not isinstance(entry, str) or not entry:
                _fail('capture_input_bad_baseline',
                      f'baseline.{roster_key}: every entry must be a '
                      'non-empty string')

    hub = baseline['hub']
    if not isinstance(hub, dict):
        _fail('capture_input_bad_baseline', 'baseline.hub: expected a mapping')
    hub_name = hub.get('name')
    if not isinstance(hub_name, str) or not hub_name:
        _fail('capture_input_bad_baseline',
              'baseline.hub.name: expected a non-empty string')
    if hub_name in classified:
        _fail('capture_input_bad_baseline',
              f'baseline: hub name {hub_name!r} collides with a classified '
              'workload')

    overrides = baseline.get('lifecycle_overrides')
    if overrides is not None:
        if not isinstance(overrides, dict):
            _fail('capture_input_bad_baseline',
                  'baseline.lifecycle_overrides: expected a mapping')
        for name, lifecycle in overrides.items():
            if name not in classified:
                _fail('capture_input_bad_baseline',
                      f'baseline.lifecycle_overrides: {name!r} is not a '
                      'classified workload')
            if not isinstance(lifecycle, dict) \
                    or set(lifecycle) != _LIFECYCLE_KEYS:
                _fail('capture_input_bad_baseline',
                      f'baseline.lifecycle_overrides[{name!r}]: expected '
                      'exactly the lifecycle keys')
            for field, value in lifecycle.items():
                if isinstance(value, bool) or not isinstance(value, int) \
                        or value < 0:
                    _fail('capture_input_bad_baseline',
                          f'baseline.lifecycle_overrides[{name!r}].'
                          f'{field}: expected a non-negative integer')

    expected_size = baseline.get('expected_image_roster_size')
    if expected_size is not None \
            and (isinstance(expected_size, bool)
                 or not isinstance(expected_size, int)
                 or expected_size < 0):
        _fail('capture_input_bad_baseline',
              'baseline.expected_image_roster_size: expected a '
              'non-negative integer')
    return classified


def _lifecycle_for(class_key, baseline, name):
    overrides = baseline.get('lifecycle_overrides') or {}
    if name in overrides:
        return dict(overrides[name])
    ceremony, steady = _LIFECYCLE_DEFAULTS[class_key]
    return {'ceremony_replicas': ceremony, 'steady_replicas': steady}


def _check_roster(baseline, workloads):
    roster = set(baseline['image_roster'])
    prefix = archive.REGISTRY_PREFIX
    for workload in workloads:
        for container in workload['containers']:
            image = container['image']
            if not image.startswith(prefix):
                continue
            bare = image[len(prefix):]
            if bare not in roster:
                _fail('capture_image_not_in_roster',
                      f'{workload["name"]}: image {image!r} is under the '
                      'registry prefix but its bare name is missing from '
                      'baseline.image_roster')
    expected_size = baseline.get('expected_image_roster_size')
    if expected_size is not None \
            and len(baseline['image_roster']) != expected_size:
        _fail('capture_image_roster_size_mismatch',
              f'baseline.image_roster holds {len(baseline["image_roster"])} '
              f'entries but the capture document expects {expected_size}')


def build_candidate(snapshot, baseline, captured_at, source_sha, digest):
    """Build the candidate manifest from a parsed snapshot + baseline.

    Contract: ``snapshot`` must be the output of :func:`parse_snapshot` and
    ``baseline`` the caller's classification record (validated here for
    shape). Feeding hand-rolled structures that violate those internal
    contracts may raise :class:`CaptureError` or a plain Python exception;
    the candidate is validated with the loader before being returned
    (D-M7-11); any loader rejection surfaces as
    ``capture_manifest_invalid``.
    """
    for value, what in ((captured_at, 'captured_at'),
                        (source_sha, 'source_sha'),
                        (digest, 'capture_digest')):
        if not isinstance(value, str) or not value:
            _fail('capture_input_bad_type',
                  f'{what}: expected a non-empty string')
    if not _CANONICAL_TIMESTAMP_RE.fullmatch(captured_at):
        _fail('capture_input_bad_type',
              'captured_at: expected a canonical UTC timestamp '
              '(YYYY-MM-DDTHH:MM:SS[.fff]Z with an uppercase Z)')

    classified = _validate_baseline(baseline)
    hub_name = baseline['hub']['name']

    hub_entries = [entry for entry in snapshot['workloads']
                   if entry['name'] == hub_name]
    if not hub_entries:
        _fail('capture_hub_missing',
              f'hub {hub_name!r} is not present in the capture document; '
              'hub custody requires the live hub Deployment to be captured')
    for entry in hub_entries:
        if entry['kind'] != 'Deployment':
            # The hub custody target is a Deployment (probe-grounded); a
            # non-Deployment entry under the hub name (or an extra one
            # besides the Deployment) must not slip through the name-only
            # drift exemption (review round 2 N1).
            _fail('capture_hub_kind_mismatch',
                  f'hub {hub_name!r}: snapshot entry kind is '
                  f'{entry["kind"]!r}; the hub custody target must be a '
                  'Deployment')

    workloads = []
    for entry in snapshot['workloads']:
        name = entry['name']
        if name == hub_name:
            continue  # custody record, never a workload (D-M7-7)
        class_key = classified.get(name)
        if class_key is None:
            _fail('capture_unclassified_workload',
                  f'{name}: workload is not classified in the baseline '
                  '(cohort/successor/infra); pinning class is a human '
                  'decision, the tool never guesses')
        workloads.append({
            'name': name,
            'kind': entry['kind'],
            'class': class_key,
            'lifecycle': _lifecycle_for(class_key, baseline, name),
            'uid': entry['uid'],
            'containers': [_manifest_container(c)
                           for c in entry['containers']],
            'pvc': copy.deepcopy(entry['pvc']),
        })
    workloads.sort(key=lambda workload: (workload['kind'], workload['name']))

    _check_roster(baseline, workloads)

    manifest = {
        'schema': loader.SCHEMA,
        'revision': baseline['revision'],
        'supersedes': baseline['supersedes'],
        'generated_from': {
            'captured_at': captured_at,
            'capture_digest': digest,
            'source_sha': source_sha,
            'verifier_version': CAPTURE_VERIFIER_VERSION,
        },
        'namespace': loader.NAMESPACE,
        'marker': {
            'name': loader.MARKER_NAME,
            'uid': snapshot['marker']['uid'],
            'data': dict(snapshot['marker']['data']),
        },
        'workloads': workloads,
        'image_roster': list(baseline['image_roster']),
        'actor_roster': list(baseline['actor_roster']),
        'leaf_roster': list(baseline['leaf_roster']),
        'proof_requirements': copy.deepcopy(baseline['proof_requirements']),
        'migration': copy.deepcopy(baseline['migration']),
        'consumer_contract': copy.deepcopy(baseline['consumer_contract']),
        'hub': copy.deepcopy(baseline['hub']),
        'evidence_policy': copy.deepcopy(baseline['evidence_policy']),
        'waivers': [],  # consume-on-rebaseline (D-M6-7 / D-M7-10)
        'review': copy.deepcopy(baseline['review']),
    }
    try:
        loader._validate(manifest)
    except loader.ManifestError as exc:
        _fail('capture_manifest_invalid',
              f'candidate manifest rejected by the loader: {exc.reason}: '
              f'{exc}')
    return manifest


# ---------------------------------------------------------------------------
# Diff (D-M7-12)
# ---------------------------------------------------------------------------

_SCALAR_FIELDS = (
    'schema', 'namespace', 'revision', 'supersedes', 'image_roster',
    'actor_roster', 'leaf_roster', 'proof_requirements', 'migration',
    'consumer_contract', 'hub', 'evidence_policy', 'waivers', 'review',
)

_WORKLOAD_FIELDS = ('class', 'lifecycle', 'uid', 'containers', 'pvc')


def _row(op, path, before, after):
    return {'op': op, 'path': path,
            'before': copy.deepcopy(before),
            'after': copy.deepcopy(after)}


def _diff_manifest_field(rows, reference, candidate, field):
    if field not in reference:
        rows.append(_row('added', field, None, candidate[field]))
        return
    if field not in candidate:
        rows.append(_row('removed', field, reference[field], None))
        return
    if reference[field] != candidate[field]:
        rows.append(_row('changed', field, reference[field],
                         candidate[field]))


def _diff_generated_from(rows, reference, candidate):
    ref_value = reference.get('generated_from')
    cand_value = candidate.get('generated_from')
    if not isinstance(ref_value, dict) or not isinstance(cand_value, dict):
        _diff_manifest_field(rows, reference, candidate, 'generated_from')
        return
    for key in sorted(set(ref_value) | set(cand_value)):
        path = f'generated_from/{key}'
        if key not in ref_value:
            rows.append(_row('added', path, None, cand_value[key]))
        elif key not in cand_value:
            rows.append(_row('removed', path, ref_value[key], None))
        elif ref_value[key] != cand_value[key]:
            rows.append(_row('changed', path, ref_value[key],
                             cand_value[key]))


def _diff_marker(rows, reference, candidate):
    ref_value = reference.get('marker')
    cand_value = candidate.get('marker')
    if not isinstance(ref_value, dict) or not isinstance(cand_value, dict):
        _diff_manifest_field(rows, reference, candidate, 'marker')
        return
    for key in ('name', 'uid'):
        if ref_value.get(key) != cand_value.get(key):
            rows.append(_row('changed', f'marker/{key}',
                             ref_value.get(key), cand_value.get(key)))
    ref_data = ref_value.get('data')
    cand_data = cand_value.get('data')
    if not isinstance(ref_data, dict) or not isinstance(cand_data, dict):
        if ref_data != cand_data:
            rows.append(_row('changed', 'marker/data', ref_data, cand_data))
        return
    for key in sorted(set(ref_data) | set(cand_data)):
        if ref_data.get(key) != cand_data.get(key):
            rows.append(_row('changed', f'marker/data/{key}',
                             ref_data.get(key), cand_data.get(key)))


def _workload_key(workload):
    return (workload.get('kind'), workload.get('name'))


def _diff_workloads(rows, reference, candidate):
    ref_index = {}
    for workload in reference:
        if isinstance(workload, dict):
            ref_index[_workload_key(workload)] = workload
    cand_index = {}
    for workload in candidate:
        if isinstance(workload, dict):
            cand_index[_workload_key(workload)] = workload

    for key in sorted(cand_index):
        kind, name = key
        if key not in ref_index:
            rows.append(_row('added', f'workloads/{kind}/{name}',
                             None, cand_index[key]))
    for key in sorted(ref_index):
        kind, name = key
        if key not in cand_index:
            rows.append(_row('removed', f'workloads/{kind}/{name}',
                             ref_index[key], None))
    for key in sorted(set(ref_index) & set(cand_index)):
        kind, name = key
        ref_workload = ref_index[key]
        cand_workload = cand_index[key]
        for field in _WORKLOAD_FIELDS:
            ref_field = ref_workload.get(field)
            cand_field = cand_workload.get(field)
            if ref_field != cand_field:
                rows.append(_row(
                    'changed', f'workloads/{kind}/{name}/{field}',
                    ref_field, cand_field))


def diff_manifests(reference, candidate):
    """Deterministic delta rows between two manifests.

    ``reference=None`` → first-run mode: one ``added`` row per top-level
    key. Comparison mode emits fine-grained rows: ``workloads/<kind>/<name>``
    for added/removed workloads, ``workloads/<kind>/<name>/<field>`` for
    changed fields, ``marker/...``, ``generated_from/...`` and whole-field
    rows for the remaining top-level keys. Rows are sorted by (op, path);
    inputs are never mutated.

    Both inputs are expected to be loader-valid manifests (the dry run
    diffs a frozen reference against a capture-produced candidate);
    malformed structures are not diagnosed — non-mapping workload entries
    are ignored and duplicate workload keys collapse.
    """
    if not isinstance(candidate, dict):
        _fail('capture_input_bad_type',
              'candidate: expected a manifest mapping')
    if reference is None:
        rows = [_row('added', key, None, candidate[key])
                for key in sorted(candidate)]
        rows.sort(key=lambda row: (row['op'], row['path']))
        return rows
    if not isinstance(reference, dict):
        _fail('capture_input_bad_type',
              'reference: expected a manifest mapping or None')

    rows = []
    for field in _SCALAR_FIELDS:
        _diff_manifest_field(rows, reference, candidate, field)
    _diff_generated_from(rows, reference, candidate)
    _diff_marker(rows, reference, candidate)
    _diff_workloads(rows, reference.get('workloads') or [],
                    candidate.get('workloads') or [])
    rows.sort(key=lambda row: (row['op'], row['path']))
    return rows


# ---------------------------------------------------------------------------
# Composite entry point
# ---------------------------------------------------------------------------

def capture(doc, baseline, captured_at, source_sha, reference=None):
    """Run the full M7 capture pipeline; returns a plain result dict.

    ``{snapshot, manifest, capture_digest, diff}`` — pure and deterministic.
    """
    digest = capture_digest(doc)
    snapshot = parse_snapshot(doc)
    manifest = build_candidate(snapshot, baseline, captured_at, source_sha,
                               digest)
    diff = diff_manifests(reference, manifest)
    return {'snapshot': snapshot, 'manifest': manifest,
            'capture_digest': digest, 'diff': diff}