"""Fail-closed drift verifier for the STAGING baseline (M2 engine).

Compares a loaded baseline manifest (the declarative DATA half, see
``loader.py``) against a live-cluster snapshot and reports every drift as a
structured finding. The lifecycle phase (``ceremony``/``steady``/``scaled``)
is engine-side scheme state passed by the caller — it is NOT manifest data.

Contract highlights (encoded by ``drift_test.py``, ExecPlan "M2
implementation plan", decisions D-M2-1..6):

- ``verify(manifest, snapshot, phase)`` is the ONLY comparison entry point.
  FAIL-CLOSED: it raises ONLY :class:`DriftError` for input-contract (shape)
  violations and returns a well-formed report otherwise. No other exception
  type may ever escape. Value mismatches against the manifest/engine
  constants are FINDINGS, never exceptions — a clean split for the runner:
  ``DriftError`` = capture/invocation bug; findings = cluster/manifest drift.
- Class decides severity (D-M2-1): ``cohort``/``successor`` -> ``halt``;
  ``infra`` -> ``track`` (tracked, never halts — audit S5); ``ignored`` ->
  not compared at all. Unexpected workloads and marker/global findings are
  always ``halt``.
- Phase math (D-M2-2): ``ceremony``/``steady`` require live replicas to EQUAL
  ceremony/steady_replicas; ``scaled`` requires live replicas >=
  steady_replicas (scale-out tolerated, scale-in is drift). Readiness (status
  ints + observedGeneration) applies only when the effective expected
  replicas > 0 — rep-0 deployments legitimately omit status fields (census
  evidence; frozen ``initial()`` mirror).
- Image contract (D-M2-3): manifest carries {image, digest}; the live image
  is ONE string ``<ref>@sha256:<64hex>``; exactly one ``@`` and no tag in the
  ref (a ``:`` after the last ``/`` is rejected).
- The hub is not a workload (D-M2-4): live records named exactly the hub name
  are exempt from the unexpected-workload check (hub custody is the existing
  engine's job, M8).
- Roster-vs-containers (D-M3-1, M3): every manifest container whose image is
  under the engine registry prefix (``archive.REGISTRY_PREFIX``) must name a
  service in ``image_roster``, else the halt finding
  ``drift_manifest_image_roster_mismatch`` fires (one per offending
  container; foreign images exempt; roster superset tolerated; all classes,
  every phase). It is a FINDING, never a raise.
- Manifest shape is re-checked defensively (missing fields / bad types /
  empty collections) so ``verify()`` is total even over hand-crafted dicts;
  value-level content (digest formats, names) is loader territory and is NOT
  re-validated — a malformed digest VALUE surfaces as a finding.
- Report is deterministic: findings sorted by
  (workload or '', code, field or '', str(expected), str(observed));
  ``ok`` = no halt-severity finding.
"""

import re

import archive
import loader

DRIFT_VERIFIER_VERSION = '1.0.0'

PHASES = frozenset({'ceremony', 'steady', 'scaled'})

SEVERITY_HALT = 'halt'
SEVERITY_TRACK = 'track'

_MARKER_DATA_KEYS = ('knownRolloutOperation', 'generation', 'dataPVC')

_SNAPSHOT_TOP_KEYS = frozenset({'namespace', 'marker', 'workloads'})
_SNAPSHOT_MARKER_KEYS = frozenset({'name', 'uid', 'data'})
_SNAPSHOT_MARKER_DATA_KEYS = frozenset(_MARKER_DATA_KEYS)
_SNAPSHOT_CONTAINER_KEYS = frozenset({'name', 'image'})
_SNAPSHOT_PVC_KEYS = frozenset({'name', 'uid', 'claimName'})
_SNAPSHOT_ENTRY_KEYS = frozenset({
    'kind', 'name', 'uid', 'replicas', 'generation', 'observedGeneration',
    'updatedReplicas', 'readyReplicas', 'availableReplicas', 'containers',
    'pvc',
})

_STATUS_FIELDS = ('updatedReplicas', 'readyReplicas', 'availableReplicas')
_PVC_KEYS_ORDERED = ('name', 'uid', 'claimName')

# One '@', lowercase 64-hex digest; the tag rule (no ':' after the last '/')
# is applied separately in _split_image.
_IMAGE_RE = re.compile(r'^([^\s@]+)@sha256:([0-9a-f]{64})$')

# class -> severity (D-M2-1). 'ignored' is absent on purpose: those workloads
# are never compared.
_CLASS_SEVERITY = {'cohort': SEVERITY_HALT, 'successor': SEVERITY_HALT,
                   'infra': SEVERITY_TRACK}


class DriftError(Exception):
    """Input-contract violation carrying a stable snake_case reason token."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def _fail(reason, message):
    raise DriftError(reason, message)


def _manifest_missing(what):
    _fail('drift_manifest_missing_field', f'{what}: missing')


def _manifest_bad_type(what):
    _fail('drift_manifest_bad_type', f'{what}: unexpected type')


def _manifest_empty(what):
    _fail('drift_manifest_empty', f'{what}: must not be empty')


def _snapshot_missing(what):
    _fail('drift_snapshot_missing_field', f'{what}: missing')


def _snapshot_unknown(what):
    _fail('drift_snapshot_unknown_field', f'{what}: unknown key')


def _snapshot_bad_type(what):
    _fail('drift_snapshot_bad_type', f'{what}: unexpected type')


def _snapshot_empty(what):
    _fail('drift_snapshot_empty', f'{what}: must not be empty')


def _snapshot_bad_image(what):
    _fail('drift_snapshot_bad_image',
          f'{what}: expected <ref>@sha256:<64 lowercase hex> (no tag)')


def _render_keys(keys):
    """Type-safe rendering for error messages (mixed key types must not
    crash sorted())."""
    return sorted(
        key if isinstance(key, str) else f'<{type(key).__name__}>'
        for key in keys
    )


def _check_exact_keys(value, expected, what, *, unknown_token=None):
    keys = set(value)
    missing = expected - keys
    if missing:
        _fail('drift_snapshot_missing_field',
              f'{what}: missing {_render_keys(missing)}')
    extra = keys - expected
    if extra and unknown_token is not None:
        _fail(unknown_token, f'{what}: unknown {_render_keys(extra)}')


def _require_mapping(value, token_fn, what):
    if not isinstance(value, dict):
        token_fn(what)
    return value


def _require_str(value, what, *, empty_token=None):
    if not isinstance(value, str):
        _fail('drift_snapshot_bad_type', f'{what}: expected string')
    if empty_token is not None and not value:
        _fail(empty_token, f'{what}: must not be empty')
    return value


def _require_int_or_none(value, what):
    """int >= 0 or None; bool is never an int."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        _fail('drift_snapshot_bad_type', f'{what}: expected int >= 0 or None')
    return value


def _require_int(value, what):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        _fail('drift_snapshot_bad_type', f'{what}: expected int >= 0')
    return value


# ---------------------------------------------------------------------------
# Input shape validation (manifest side)
# ---------------------------------------------------------------------------

def _validate_manifest_shape(manifest):
    """Defensive re-check of everything verify() reads.

    The manifest handed to verify() is normally validated loader output;
    these checks keep verify() total (never raising a non-DriftError) even
    over hand-crafted dicts. Value-level content (digest formats, name
    regexes) is loader territory and is deliberately NOT re-checked.
    """
    keys = set(manifest)
    missing = loader.TOP_LEVEL_KEYS - keys
    if missing:
        _manifest_missing(f'manifest: {_render_keys(missing)}')

    revision = manifest['revision']
    if isinstance(revision, bool) or not isinstance(revision, int):
        _manifest_bad_type('manifest.revision')

    workloads = manifest['workloads']
    if not isinstance(workloads, list):
        _manifest_bad_type('manifest.workloads')
    if not workloads:
        _manifest_empty('manifest.workloads')

    marker = _require_mapping(manifest['marker'], _manifest_bad_type,
                              'manifest.marker')
    for key in ('name', 'uid', 'data'):
        if key not in marker:
            _manifest_missing(f'manifest.marker.{key}')
    # Type-check name/uid (not just presence): marker.uid is read into a
    # finding's `expected`, so a non-str value would make the report
    # JSON-unsafe. name is never read by drift, but the guard keeps the
    # defensive layer symmetric and total.
    if not isinstance(marker['name'], str):
        _manifest_bad_type('manifest.marker.name')
    if not isinstance(marker['uid'], str):
        _manifest_bad_type('manifest.marker.uid')
    data = _require_mapping(marker['data'], _manifest_bad_type,
                            'manifest.marker.data')
    for key in _MARKER_DATA_KEYS:
        if key not in data:
            _manifest_missing(f'manifest.marker.data.{key}')
        if not isinstance(data[key], str):
            _manifest_bad_type(f'manifest.marker.data.{key}')

    # image_roster is included (M3): the roster-vs-containers consistency
    # check consumes it via set(...), so an unhashable/non-str entry must
    # raise the manifest type error here instead of leaking a TypeError
    # (the D-M2-7 fail-closed class).
    for field in ('actor_roster', 'leaf_roster', 'image_roster'):
        roster = manifest[field]
        if not isinstance(roster, list):
            _manifest_bad_type(f'manifest.{field}')
        for index, entry in enumerate(roster):
            if not isinstance(entry, str):
                _manifest_bad_type(f'manifest.{field}[{index}]')

    proof = manifest['proof_requirements']
    if not isinstance(proof, dict):
        _manifest_bad_type('manifest.proof_requirements')

    migration = _require_mapping(manifest['migration'], _manifest_bad_type,
                                 'manifest.migration')
    databases = migration.get('databases')
    if not isinstance(databases, list):
        _manifest_bad_type('manifest.migration.databases')
    for index, entry in enumerate(databases):
        if not isinstance(entry, str):
            _manifest_bad_type(f'manifest.migration.databases[{index}]')
    jobs = migration.get('jobs')
    if not isinstance(jobs, list):
        _manifest_bad_type('manifest.migration.jobs')
    for index, job in enumerate(jobs):
        what = f'manifest.migration.jobs[{index}]'
        if not isinstance(job, dict):
            _manifest_bad_type(what)
        if 'database' not in job:
            _manifest_missing(f'{what}.database')
        if not isinstance(job['database'], str):
            _manifest_bad_type(f'{what}.database')

    hub = _require_mapping(manifest['hub'], _manifest_bad_type,
                           'manifest.hub')
    if 'name' not in hub:
        _manifest_missing('manifest.hub.name')
    if not isinstance(hub['name'], str):
        _manifest_bad_type('manifest.hub.name')

    for index, workload in enumerate(workloads):
        _validate_manifest_workload(workload, f'manifest.workloads[{index}]')


def _validate_manifest_workload(workload, what):
    if not isinstance(workload, dict):
        _manifest_bad_type(what)
    for key in ('name', 'kind', 'class', 'lifecycle', 'uid', 'containers',
                'pvc'):
        if key not in workload:
            _manifest_missing(f'{what}.{key}')
    if not isinstance(workload['name'], str):
        _manifest_bad_type(f'{what}.name')
    if not isinstance(workload['kind'], str):
        _manifest_bad_type(f'{what}.kind')
    if not isinstance(workload['class'], str):
        # Type-check BEFORE the enum membership test: an unhashable value
        # (list/dict/set) would otherwise leak a TypeError out of verify().
        _manifest_bad_type(f'{what}.class')
    # The class enum is re-checked because the severity mapping is undefined
    # for any other value (fail-closed; the loader already rejects it).
    if workload['class'] not in _CLASS_SEVERITY and workload['class'] != 'ignored':
        _manifest_bad_type(f'{what}.class')
    lifecycle = _require_mapping(workload['lifecycle'], _manifest_bad_type,
                                 f'{what}.lifecycle')
    for key in ('ceremony_replicas', 'steady_replicas'):
        if key not in lifecycle:
            _manifest_missing(f'{what}.lifecycle.{key}')
        value = lifecycle[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            _manifest_bad_type(f'{what}.lifecycle.{key}')
    if not isinstance(workload['uid'], str):
        _manifest_bad_type(f'{what}.uid')
    containers = workload['containers']
    if not isinstance(containers, list):
        _manifest_bad_type(f'{what}.containers')
    if not containers:
        _manifest_empty(f'{what}.containers')
    for cindex, container in enumerate(containers):
        cwhat = f'{what}.containers[{cindex}]'
        if not isinstance(container, dict):
            _manifest_bad_type(cwhat)
        for key in ('name', 'image', 'digest'):
            if key not in container:
                _manifest_missing(f'{cwhat}.{key}')
            # Deliberately no format validation: a malformed digest VALUE is
            # loader territory and must surface as a comparison finding.
            if not isinstance(container[key], str):
                _manifest_bad_type(cwhat + '.' + key)
    pvc = workload['pvc']
    if pvc is not None:
        if not isinstance(pvc, dict):
            _manifest_bad_type(f'{what}.pvc')
        for key in _PVC_KEYS_ORDERED:
            if key not in pvc:
                _manifest_missing(f'{what}.pvc.{key}')
            if not isinstance(pvc[key], str):
                _manifest_bad_type(f'{what}.pvc.{key}')


# ---------------------------------------------------------------------------
# Input shape validation (snapshot side)
# ---------------------------------------------------------------------------

def _split_image(image, what):
    """Return (ref, digest) for a validated live image string.

    digest keeps the 'sha256:' prefix so it compares directly against the
    manifest digest field.
    """
    match = _IMAGE_RE.fullmatch(image)
    if match is None:
        _snapshot_bad_image(what)
    ref = match.group(1)
    # Tag form '<name>:<tag>' is rejected; a port ('registry:5000/name') is
    # allowed. A ':' after the last '/' can only be a tag.
    if ':' in ref[ref.rfind('/') + 1:]:
        _snapshot_bad_image(what)
    return ref, 'sha256:' + match.group(2)


def _validate_snapshot_shape(snapshot):
    keys = set(snapshot)
    missing = _SNAPSHOT_TOP_KEYS - keys
    if missing:
        _snapshot_missing(_render_keys(missing))
    extra = keys - _SNAPSHOT_TOP_KEYS
    if extra:
        _snapshot_unknown(_render_keys(extra))

    if not isinstance(snapshot['namespace'], str):
        _snapshot_bad_type('snapshot.namespace')

    marker = _require_mapping(snapshot['marker'], _snapshot_bad_type,
                              'snapshot.marker')
    _check_exact_keys(marker, _SNAPSHOT_MARKER_KEYS, 'snapshot.marker',
                      unknown_token='drift_snapshot_unknown_field')
    for key in ('name', 'uid'):
        _require_str(marker[key], f'snapshot.marker.{key}',
                     empty_token='drift_snapshot_empty')
    data = _require_mapping(marker['data'], _snapshot_bad_type,
                            'snapshot.marker.data')
    _check_exact_keys(data, _SNAPSHOT_MARKER_DATA_KEYS, 'snapshot.marker.data',
                      unknown_token='drift_snapshot_unknown_field')
    for key in _MARKER_DATA_KEYS:
        _require_str(data[key], f'snapshot.marker.data.{key}',
                     empty_token='drift_snapshot_empty')

    workloads = snapshot['workloads']
    if not isinstance(workloads, list):
        _snapshot_bad_type('snapshot.workloads')
    seen = set()
    for index, entry in enumerate(workloads):
        _validate_snapshot_entry(entry, f'snapshot.workloads[{index}]', seen)


def _validate_snapshot_entry(entry, what, seen):
    if not isinstance(entry, dict):
        _snapshot_bad_type(what)
    _check_exact_keys(entry, _SNAPSHOT_ENTRY_KEYS, what,
                      unknown_token='drift_snapshot_unknown_field')
    kind = entry['kind']
    if not isinstance(kind, str):
        _snapshot_bad_type(f'{what}.kind')
    if kind not in loader.WORKLOAD_KINDS:
        _fail('drift_snapshot_unknown_kind',
              f'{what}.kind: {kind!r} is not a tracked workload kind')
    _require_str(entry['name'], f'{what}.name',
                 empty_token='drift_snapshot_empty')
    _require_str(entry['uid'], f'{what}.uid', empty_token='drift_snapshot_empty')
    _require_int(entry['replicas'], f'{what}.replicas')
    _require_int_or_none(entry['generation'], f'{what}.generation')
    _require_int_or_none(entry['observedGeneration'],
                         f'{what}.observedGeneration')
    for field in _STATUS_FIELDS:
        _require_int_or_none(entry[field], f'{what}.{field}')

    containers = entry['containers']
    if not isinstance(containers, list):
        _snapshot_bad_type(f'{what}.containers')
    if not containers:
        _snapshot_empty(f'{what}.containers')
    seen_container_names = set()
    for cindex, container in enumerate(containers):
        cwhat = f'{what}.containers[{cindex}]'
        if not isinstance(container, dict):
            _snapshot_bad_type(cwhat)
        _check_exact_keys(container, _SNAPSHOT_CONTAINER_KEYS, cwhat,
                          unknown_token='drift_snapshot_unknown_field')
        cname = _require_str(container['name'], f'{cwhat}.name',
                             empty_token='drift_snapshot_empty')
        # Duplicate container names would collapse in the container-set
        # comparison and could mask an image drift on the dropped duplicate;
        # Kubernetes guarantees unique names, so reject the malformed capture.
        if cname in seen_container_names:
            _fail('drift_snapshot_duplicate_container',
                  f'{cwhat}: duplicate container name {cname!r}')
        seen_container_names.add(cname)
        image = container['image']
        if not isinstance(image, str):
            _snapshot_bad_type(f'{cwhat}.image')
        _split_image(image, f'{cwhat}.image')

    pvc = entry['pvc']
    if pvc is not None:
        if not isinstance(pvc, dict):
            _snapshot_bad_type(f'{what}.pvc')
        _check_exact_keys(pvc, _SNAPSHOT_PVC_KEYS, f'{what}.pvc',
                          unknown_token='drift_snapshot_unknown_field')
        for key in _PVC_KEYS_ORDERED:
            _require_str(pvc[key], f'{what}.pvc.{key}',
                         empty_token='drift_snapshot_empty')

    pair = (entry['kind'], entry['name'])
    if pair in seen:
        _fail('drift_snapshot_duplicate_workload',
              f'{what}: duplicate (kind, name) {pair!r}')
    seen.add(pair)


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------

def _finding(code, severity, workload, field, expected=None, observed=None):
    return {
        'code': code,
        'severity': severity,
        'workload': workload,
        'field': field,
        'expected': expected,
        'observed': observed,
    }


def _finding_sort_key(finding):
    return (
        finding['workload'] or '',
        finding['code'],
        finding['field'] or '',
        str(finding['expected']),
        str(finding['observed']),
    )


def _consistency_findings(manifest):
    """Manifest-internal cross-checks deferred from M1 (always halt)."""
    findings = []
    actors = set(manifest['actor_roster'])
    for role in manifest['proof_requirements']:
        if role not in actors:
            findings.append(_finding(
                'drift_manifest_proof_role_unknown', SEVERITY_HALT,
                None, None))
    for role in manifest['leaf_roster']:
        if role not in actors:
            findings.append(_finding(
                'drift_manifest_leaf_role_unknown', SEVERITY_HALT,
                None, None))
    databases = set(manifest['migration']['databases'])
    for job in manifest['migration']['jobs']:
        if job['database'] not in databases:
            findings.append(_finding(
                'drift_manifest_job_database_unknown', SEVERITY_HALT,
                None, None))
    if manifest['hub']['name'] in {w['name'] for w in manifest['workloads']}:
        findings.append(_finding(
            'drift_manifest_hub_name_collision', SEVERITY_HALT, None, None))
    # M3 (D-M3-1): roster-vs-containers. Every manifest container whose
    # image is under the engine registry prefix must name a service in
    # image_roster (direction: containers subset of roster — the roster may
    # hold non-container names like nats-hub-config-renderer). Foreign
    # images are exempt. Manifest-internal: runs for ALL classes (including
    # ignored) in every phase, independent of the snapshot. Fail-closed
    # edges: an image equal to the prefix (empty bare name) and nested-path
    # images are not roster members, so they fire.
    roster = set(manifest['image_roster'])
    prefix = archive.REGISTRY_PREFIX
    for workload in manifest['workloads']:
        for container in workload['containers']:
            image = container['image']
            if not image.startswith(prefix):
                continue
            if image[len(prefix):] not in roster:
                findings.append(_finding(
                    'drift_manifest_image_roster_mismatch', SEVERITY_HALT,
                    workload['name'], 'image_roster', None, image))
    return findings


def _global_findings(manifest, snapshot):
    """Marker/namespace identity checks (always halt; never waivable)."""
    findings = []
    if snapshot['namespace'] != loader.NAMESPACE:
        findings.append(_finding(
            'drift_namespace_mismatch', SEVERITY_HALT, None, None,
            expected=loader.NAMESPACE, observed=snapshot['namespace']))
    marker = snapshot['marker']
    if marker['name'] != loader.MARKER_NAME:
        findings.append(_finding(
            'drift_marker_name_mismatch', SEVERITY_HALT, None, None,
            expected=loader.MARKER_NAME, observed=marker['name']))
    if marker['uid'] != manifest['marker']['uid']:
        findings.append(_finding(
            'drift_marker_uid_mismatch', SEVERITY_HALT, None, None,
            expected=manifest['marker']['uid'], observed=marker['uid']))
    for key in _MARKER_DATA_KEYS:
        if marker['data'][key] != manifest['marker']['data'][key]:
            findings.append(_finding(
                'drift_marker_data_mismatch', SEVERITY_HALT, None, key,
                expected=manifest['marker']['data'][key],
                observed=marker['data'][key]))
    return findings


def _expected_replicas(phase, lifecycle, live_replicas):
    """Return (matches, expected_value_for_finding) for the phase rule."""
    if phase == 'ceremony':
        expected = lifecycle['ceremony_replicas']
        return live_replicas == expected, expected
    if phase == 'steady':
        expected = lifecycle['steady_replicas']
        return live_replicas == expected, expected
    # scaled: steady_replicas is a lower bound (scale-out tolerated).
    lower = lifecycle['steady_replicas']
    return live_replicas >= lower, lower


def _readiness_findings(severity, name, entry, phase, expected_count):
    """Frozen ready() mirror: status ints + observedGeneration.

    Applies only when the effective expected replicas > 0 (ceremony/steady)
    or live replicas > 0 (scaled). rep-0 deployments legitimately omit the
    status fields (census evidence; frozen initial() mirror).
    """
    if phase == 'scaled':
        effective = entry['replicas']
    else:
        effective = expected_count
    if effective <= 0:
        return []
    findings = []
    for field in _STATUS_FIELDS:
        if entry[field] != effective:
            findings.append(_finding(
                'drift_not_ready', severity, name, field,
                expected=effective, observed=entry[field]))
            break
    observed_generation = entry['observedGeneration']
    generation = entry['generation']
    if observed_generation is None or generation is None \
            or observed_generation < generation:
        findings.append(_finding(
            'drift_not_ready', severity, name, 'observedGeneration'))
    return findings


def _container_findings(severity, workload, entry):
    findings = []
    manifest_map = {c['name']: c for c in workload['containers']}
    live_map = {}
    for container in entry['containers']:
        live_map[container['name']] = _split_image(
            container['image'], f'{workload["name"]}.image')
    if set(manifest_map) != set(live_map):
        findings.append(_finding(
            'drift_container_set_mismatch', severity, workload['name'],
            'containers',
            expected=sorted(manifest_map), observed=sorted(live_map)))
        return findings
    for container in workload['containers']:
        name = container['name']
        ref, digest = live_map[name]
        if ref != container['image']:
            findings.append(_finding(
                'drift_image_mismatch', severity, workload['name'], 'image',
                expected=container['image'], observed=ref))
        if digest != container['digest']:
            findings.append(_finding(
                'drift_digest_mismatch', severity, workload['name'], 'digest',
                expected=container['digest'], observed=digest))
    return findings


def _pvc_findings(severity, name, manifest_pvc, live_pvc):
    if manifest_pvc is None and live_pvc is None:
        return []
    if manifest_pvc is None or live_pvc is None:
        return [_finding('drift_pvc_mismatch', severity, name, 'pvc')]
    for key in _PVC_KEYS_ORDERED:
        if manifest_pvc[key] != live_pvc[key]:
            return [_finding(
                'drift_pvc_mismatch', severity, name, key,
                expected=manifest_pvc[key], observed=live_pvc[key])]
    return []


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def verify(manifest, snapshot, phase):
    """Compare ``snapshot`` (live capture) against ``manifest`` for ``phase``.

    Returns the deterministic report dict
    ``{ok, phase, manifest_revision, verifier_version, findings}``.
    Raises ONLY :class:`DriftError` for input-contract violations.
    """
    if not isinstance(manifest, dict):
        _fail('drift_input_manifest_not_object',
              'manifest: expected a validated manifest mapping')
    if not isinstance(snapshot, dict):
        _fail('drift_input_snapshot_not_object',
              'snapshot: expected a live-capture mapping')
    if not isinstance(phase, str) or phase not in PHASES:
        _fail('drift_input_bad_phase',
              f'phase: {phase!r} is not one of {sorted(PHASES)}')

    _validate_manifest_shape(manifest)
    _validate_snapshot_shape(snapshot)

    findings = []
    findings.extend(_consistency_findings(manifest))
    findings.extend(_global_findings(manifest, snapshot))

    live_index = {(entry['kind'], entry['name']): entry
                  for entry in snapshot['workloads']}
    hub_name = manifest['hub']['name']

    for workload in manifest['workloads']:
        if workload['class'] == 'ignored':
            continue
        severity = _CLASS_SEVERITY[workload['class']]
        name = workload['name']
        entry = live_index.get((workload['kind'], name))
        if entry is None:
            findings.append(_finding(
                'drift_workload_missing', severity, name, None))
            continue
        if entry['uid'] != workload['uid']:
            findings.append(_finding(
                'drift_uid_mismatch', severity, name, 'uid',
                expected=workload['uid'], observed=entry['uid']))
        findings.extend(_container_findings(severity, workload, entry))
        matches, expected_count = _expected_replicas(
            phase, workload['lifecycle'], entry['replicas'])
        if not matches:
            findings.append(_finding(
                'drift_replicas_mismatch', severity, name, 'replicas',
                expected=expected_count, observed=entry['replicas']))
        findings.extend(_readiness_findings(
            severity, name, entry, phase, expected_count))
        findings.extend(_pvc_findings(severity, name, workload['pvc'],
                                      entry['pvc']))

    manifest_keys = {(w['kind'], w['name']) for w in manifest['workloads']}
    for entry in snapshot['workloads']:
        if (entry['kind'], entry['name']) not in manifest_keys \
                and entry['name'] != hub_name:
            findings.append(_finding(
                'drift_unexpected_workload', SEVERITY_HALT, entry['name'],
                None))

    findings.sort(key=_finding_sort_key)
    return {
        'ok': not any(f['severity'] == SEVERITY_HALT for f in findings),
        'phase': phase,
        'manifest_revision': manifest['revision'],
        'verifier_version': DRIFT_VERIFIER_VERSION,
        'findings': findings,
    }