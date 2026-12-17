"""M8 runner — pure custody/contract/evidence verification + terminal receipt.

Naming note: ``baseline_runner`` (not ``runner``) because the frozen
``nats-rollout-preservation`` directory ships its own ``runner.py`` and
``oracle_test.py`` puts that directory first on ``sys.path`` — an
unprefixed name resolves order-dependently across the suite.

Scope (ExecPlan "M8 implementation plan", step 10): the verification half
of the Stage-B runner migration. The frozen ``stage-b-runner.py`` node
mechanics (root lock, ACL pin, code-binding check, apply loop) stay frozen
until the M11 owner ceremony; this module supplies the new-verifier
functions and the terminal receipt builder the migrated runner binds to
(audit S4: generalize the receipt/READY literals; audit S8: a contract
change remains a root ceremony a manifest revision cannot replace).

Design invariants:

- PURE functions: no I/O, no cluster, no network; identical inputs yield
  identical outputs; inputs are never mutated (M6/M7 discipline).
- Only :class:`RunnerError` escapes for input-contract (shape) violations
  of this module's own arguments; every value mismatch against the manifest
  is a FINDING (halt severity), never an exception — the clean split for
  the M8 runner (ExecPlan:467-469): tooling bug vs cluster/manifest drift.
  ``run()`` additionally propagates ``CaptureError``/``DriftError`` from the
  underlying engines for THEIR argument contracts.
- Hub custody (D-M2-4) runs over the RAW capture document: parsed snapshot
  entries drop volumes/securityContext and carry ``pvc=None`` for
  Deployments, so custody needs the raw k8s objects. Structural checks
  (single broker/volume, jsdata mount path) are engine custody carve-outs
  (ExecPlan M3 row 8) and are deliberately NOT duplicated here; the runner
  resolves and compares the manifest-carried identity + security values
  only, fail-closed when a value cannot be resolved.
- The terminal receipt binds ``manifest_revision`` +
  ``drift.DRIFT_VERIFIER_VERSION`` + the four verdict slots + provenance.
  An unsupplied contract/evidence slot is ``provided: false`` — never a
  silent pass: the live contract/evidence feeds are M11 owner ceremony
  inputs (the cluster is HALT and the files are root-owned), and a receipt
  can never claim a check that did not happen.
"""

import hashlib
import json

import capture
import drift

RUNNER_RECEIPT_SCHEMA = 'voice-staging-baseline-terminal-receipt-v1'

# The five security values carried by manifest.hub.security (loader
# _validate_hub). The first two live at pod level, the rest on the 'nats'
# container (frozen structure: nats-known-baseline/stage_runtime.py:26-47,
# verified against the live capture document of 2026-12-17).
SECURITY_FIELDS = ('fsGroup', 'fsGroupChangePolicy', 'runAsUser',
                   'runAsGroup', 'runAsNonRoot')

_POD_SECURITY_FIELDS = ('fsGroup', 'fsGroupChangePolicy')

_HUB_VOLUME_NAME = 'jsdata'
_HUB_CONTAINER_NAME = 'nats'
_PVC_BOUND = 'Bound'


class RunnerError(Exception):
    """Input-contract violation carrying a stable snake_case reason token."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def _fail(reason, message):
    raise RunnerError(reason, message)


def _finding(code, field, expected, observed):
    return {
        'code': code,
        'severity': drift.SEVERITY_HALT,
        'field': field,
        'expected': expected,
        'observed': observed,
    }


def _verdict(findings):
    return {'ok': not findings, 'findings': findings}


def _canonical(row):
    """Frozen canonical form (nats-rollout-preservation operator_retirement.
    py:42): sha256 of sort_keys compact JSON. Byte-compatibility with the
    frozen contract pin is the point — do NOT "improve" it (no allow_nan,
    no indent)."""
    return hashlib.sha256(
        json.dumps(row, sort_keys=True, separators=(',', ':')).encode()
    ).hexdigest()


# ---------------------------------------------------------------------------
# Input-contract validation (RunnerError dialect)
# ---------------------------------------------------------------------------

def _require_manifest(manifest):
    if not isinstance(manifest, dict):
        _fail('runner_manifest_bad_type',
              'manifest: expected a validated manifest mapping')


def _require_hub(manifest):
    hub = manifest.get('hub')
    if not isinstance(hub, dict):
        _fail('runner_manifest_missing_field', 'manifest.hub: missing')
    for field in ('name', 'claim', 'pv'):
        value = hub.get(field)
        if not isinstance(value, str) or not value:
            _fail('runner_manifest_bad_type',
                  f'manifest.hub.{field}: expected a non-empty string')
    if not isinstance(hub.get('security'), dict):
        _fail('runner_manifest_missing_field',
              'manifest.hub.security: missing')
    return hub


def _require_list(doc, key):
    value = doc.get(key)
    if not isinstance(value, dict):
        _fail('runner_doc_bad_type',
              f'doc.{key}: expected a kubectl List mapping')
    items = value.get('items')
    if not isinstance(items, list):
        _fail('runner_doc_bad_type',
              f'doc.{key}: expected a list under key items')
    return items


def _require_verdict(verdict, what):
    if (not isinstance(verdict, dict)
            or not isinstance(verdict.get('ok'), bool)
            or not isinstance(verdict.get('findings'), list)):
        _fail('runner_receipt_bad_argument',
              f'{what}: expected a verdict mapping with ok/findings')
    return verdict


def _named_item(items, name):
    for item in items:
        metadata = item.get('metadata') if isinstance(item, dict) else None
        if (isinstance(metadata, dict)
                and metadata.get('name') == name):
            return item
    return None


# ---------------------------------------------------------------------------
# Hub custody (D-M2-4)
# ---------------------------------------------------------------------------

def verify_hub_custody(manifest, doc):
    """Verify manifest-carried hub identity + security over the RAW capture
    document.

    ``doc`` is the raw capture document (kubectl List mappings under
    ``deployments``/``pvcs``), NOT the parsed snapshot. Checks (all
    halt-severity findings):

    1. the hub Deployment (``hub.name``) is present
       (``runner_hub_missing``);
    2. exactly one ``jsdata``-named PVC-backed volume resolves and its
       ``claimName`` equals ``hub.claim`` (``runner_hub_claim_mismatch``);
    3. the five manifest-carried security values equal ``hub.security``
       field-by-field (``runner_hub_security_mismatch``);
    4. the ``hub.claim`` PVC is present (``runner_hub_pvc_missing``),
       ``Bound`` (``runner_hub_pvc_not_bound``) and bound to ``hub.pv``
       (``runner_hub_pv_mismatch``).

    Returns ``{ok, findings}`` with findings
    ``{code, severity, field, expected, observed}`` (no ``workload`` key —
    the hub is custody, never a workload). Raises only :class:`RunnerError`.
    """
    _require_manifest(manifest)
    hub = _require_hub(manifest)
    if not isinstance(doc, dict):
        _fail('runner_doc_bad_type',
              'doc: expected the raw capture document mapping')
    deployments = _require_list(doc, 'deployments')
    pvcs = _require_list(doc, 'pvcs')

    findings = []
    hub_deployment = _named_item(deployments, hub['name'])
    if hub_deployment is None:
        findings.append(_finding('runner_hub_missing', 'hub',
                                 hub['name'], None))
    else:
        findings.extend(_pod_custody_findings(hub, hub_deployment))
    findings.extend(_pvc_custody_findings(hub, pvcs))
    return _verdict(findings)


def _pod_custody_findings(hub, deployment):
    findings = []
    spec = deployment.get('spec')
    pod = None
    if isinstance(spec, dict):
        template = spec.get('template')
        if isinstance(template, dict):
            pod = template.get('spec')
    if not isinstance(pod, dict):
        pod = {}

    # jsdata claim resolution — fail-closed: exactly one jsdata PVC-backed
    # volume must resolve. The structural single-volume invariant itself is
    # an engine carve-out; this only resolves the manifest-carried claim.
    volumes = pod.get('volumes')
    jsdata = []
    if isinstance(volumes, list):
        jsdata = [
            volume for volume in volumes
            if isinstance(volume, dict)
            and volume.get('name') == _HUB_VOLUME_NAME
            and isinstance(volume.get('persistentVolumeClaim'), dict)
        ]
    claim_observed = None
    if len(jsdata) == 1:
        claim_observed = jsdata[0]['persistentVolumeClaim'].get('claimName')
    if claim_observed != hub['claim']:
        findings.append(_finding('runner_hub_claim_mismatch', 'hub.claim',
                                 hub['claim'], claim_observed))

    # The five manifest-carried security values. Unresolvable levels read
    # as None and therefore mismatch — fail-closed.
    pod_security = pod.get('securityContext')
    containers = pod.get('containers')
    nats = []
    if isinstance(containers, list):
        nats = [container for container in containers
                if isinstance(container, dict)
                and container.get('name') == _HUB_CONTAINER_NAME]
    container_security = None
    if len(nats) == 1:
        security = nats[0].get('securityContext')
        if isinstance(security, dict):
            container_security = security
    for field in SECURITY_FIELDS:
        if field in _POD_SECURITY_FIELDS:
            observed = (pod_security.get(field)
                        if isinstance(pod_security, dict) else None)
        else:
            observed = (container_security.get(field)
                        if container_security is not None else None)
        expected = hub['security'].get(field)
        if observed != expected:
            findings.append(_finding('runner_hub_security_mismatch', field,
                                     expected, observed))
    return findings


def _pvc_custody_findings(hub, pvcs):
    findings = []
    pvc = _named_item(pvcs, hub['claim'])
    if pvc is None:
        findings.append(_finding('runner_hub_pvc_missing', 'hub.claim',
                                 hub['claim'], None))
        return findings
    status = pvc.get('status')
    phase = status.get('phase') if isinstance(status, dict) else None
    if phase != _PVC_BOUND:
        findings.append(_finding('runner_hub_pvc_not_bound',
                                 'pvc.status.phase', _PVC_BOUND, phase))
    spec = pvc.get('spec')
    volume_name = spec.get('volumeName') if isinstance(spec, dict) else None
    if volume_name != hub['pv']:
        findings.append(_finding('runner_hub_pv_mismatch',
                                 'pvc.spec.volumeName', hub['pv'],
                                 volume_name))
    return findings


# ---------------------------------------------------------------------------
# Consumer contract (digest-only; audit S8)
# ---------------------------------------------------------------------------

def verify_consumer_contract(manifest, active_contract):
    """``canonical(active_contract) == consumer_contract.digest``.

    ``active_contract`` is the active-contract JSON document the M11 owner
    ceremony supplies (root-owned on the node; the cluster is HALT, so the
    live feed is not available to this module). The check is digest-only —
    it does not re-derive streams/subjects. Returns ``{ok, findings}``;
    raises only :class:`RunnerError`.
    """
    _require_manifest(manifest)
    contract = manifest.get('consumer_contract')
    if (not isinstance(contract, dict)
            or not isinstance(contract.get('digest'), str)):
        _fail('runner_manifest_bad_type',
              'manifest.consumer_contract.digest: expected a sha256 string')
    if not isinstance(active_contract, dict):
        _fail('runner_input_bad_contract',
              'active_contract: expected the active-contract JSON document '
              'mapping')
    expected = contract['digest']
    observed = _canonical(active_contract)
    findings = []
    if observed != expected:
        findings.append(_finding(
            'runner_contract_digest_mismatch',
            'consumer_contract.digest', expected, observed))
    return _verdict(findings)


# ---------------------------------------------------------------------------
# Evidence custody
# ---------------------------------------------------------------------------

def verify_evidence_policy(manifest, evidence_files):
    """Compare ``evidence_files`` (name -> ``{sha256, bytes}``) against
    ``evidence_policy.retained_files``.

    Every retained name must be present (``runner_evidence_missing``) with
    matching sha256 (``runner_evidence_sha256_mismatch``) and byte count
    (``runner_evidence_bytes_mismatch``). An empty ``retained_files`` (the
    recorded manifest v1 gap — root-owned node files, M11) is trivially
    satisfied; the runner does not invent entries. Returns ``{ok,
    findings}``; raises only :class:`RunnerError`.
    """
    _require_manifest(manifest)
    policy = manifest.get('evidence_policy')
    if (not isinstance(policy, dict)
            or not isinstance(policy.get('retained_files'), dict)):
        _fail('runner_manifest_bad_type',
              'manifest.evidence_policy.retained_files: expected a mapping')
    if not isinstance(evidence_files, dict):
        _fail('runner_input_bad_evidence',
              'evidence_files: expected a name -> {sha256, bytes} mapping')
    retained = policy['retained_files']
    findings = []
    for name in sorted(retained):
        entry = retained[name]
        field = f'evidence_policy.retained_files[{name}]'
        observed = evidence_files.get(name)
        if observed is None:
            findings.append(_finding(
                'runner_evidence_missing', field,
                entry.get('sha256'), None))
            continue
        if (not isinstance(observed, dict)
                or not isinstance(observed.get('sha256'), str)
                or isinstance(observed.get('bytes'), bool)
                or not isinstance(observed.get('bytes'), int)):
            _fail('runner_input_bad_evidence',
                  f'evidence_files[{name!r}]: expected sha256 string and '
                  'bytes integer')
        if observed['sha256'] != entry.get('sha256'):
            findings.append(_finding(
                'runner_evidence_sha256_mismatch',
                field + '.sha256', entry.get('sha256'),
                observed['sha256']))
        if observed['bytes'] != entry.get('bytes'):
            findings.append(_finding(
                'runner_evidence_bytes_mismatch',
                field + '.bytes', entry.get('bytes'), observed['bytes']))
    return _verdict(findings)


# ---------------------------------------------------------------------------
# Terminal receipt (audit S4)
# ---------------------------------------------------------------------------

def _slot(verdict):
    if verdict is None:
        return {'provided': False, 'ok': None, 'findings': []}
    return {'provided': True,
            'ok': verdict['ok'],
            'findings': list(verdict['findings'])}


def build_receipt(manifest, drift_report, custody_verdict,
                  contract_verdict, evidence_verdict,
                  capture_digest, captured_at):
    """Bind the terminal receipt to the manifest revision + verifier version.

    The receipt schema is :data:`RUNNER_RECEIPT_SCHEMA`; it embeds the four
    verdict slots (drift and custody are always provided; contract/evidence
    are ``provided: false`` when the caller supplied no document — an
    unsupplied check is never recorded as a pass) and the provenance
    (``capture_digest``, ``captured_at``). ``ok`` is the AND of the
    provided verdicts.

    The drift report must be consistent with the bound manifest revision
    and the engine verifier version — a receipt must never bind a revision
    its embedded drift verdict was not produced for. Raises only
    :class:`RunnerError`.
    """
    _require_manifest(manifest)
    revision = manifest.get('revision')
    if isinstance(revision, bool) or not isinstance(revision, int):
        _fail('runner_manifest_bad_type',
              'manifest.revision: expected an integer')
    if (not isinstance(drift_report, dict)
            or not isinstance(drift_report.get('ok'), bool)
            or not isinstance(drift_report.get('findings'), list)):
        _fail('runner_receipt_bad_argument',
              'drift_report: expected a drift report mapping with '
              'ok/findings')
    if drift_report.get('manifest_revision') != revision:
        _fail('runner_receipt_inconsistent_revision',
              'drift_report.manifest_revision does not match '
              'manifest.revision; the receipt must not bind a revision '
              'the embedded drift verdict was not produced for')
    if (drift_report.get('verifier_version')
            != drift.DRIFT_VERIFIER_VERSION):
        _fail('runner_receipt_inconsistent_verifier',
              'drift_report.verifier_version does not match the engine '
              'DRIFT_VERIFIER_VERSION')
    for value, what in ((capture_digest, 'capture_digest'),
                        (captured_at, 'captured_at')):
        if not isinstance(value, str) or not value:
            _fail('runner_receipt_bad_argument',
                  f'{what}: expected a non-empty string')

    drift_slot = {'provided': True,
                  'ok': drift_report['ok'],
                  'findings': list(drift_report['findings'])}
    custody_slot = _slot(_require_verdict(custody_verdict,
                                          'custody_verdict'))
    contract_slot = (_slot(contract_verdict) if contract_verdict is None
                     else _slot(_require_verdict(contract_verdict,
                                                 'contract_verdict')))
    evidence_slot = (_slot(evidence_verdict) if evidence_verdict is None
                     else _slot(_require_verdict(evidence_verdict,
                                                 'evidence_verdict')))

    ok = drift_slot['ok'] and custody_slot['ok']
    for slot in (contract_slot, evidence_slot):
        if slot['provided'] and not slot['ok']:
            ok = False

    return {
        'schema': RUNNER_RECEIPT_SCHEMA,
        'ok': ok,
        'manifest_revision': revision,
        'verifier_version': drift.DRIFT_VERIFIER_VERSION,
        'verdicts': {
            'drift': drift_slot,
            'custody': custody_slot,
            'contract': contract_slot,
            'evidence': evidence_slot,
        },
        'provenance': {
            'capture_digest': capture_digest,
            'captured_at': captured_at,
        },
    }


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def run(manifest, doc, phase, captured_at,
        active_contract=None, evidence_files=None):
    """Full verification pass; returns the terminal receipt.

    ``capture.parse_snapshot(doc)`` → ``drift.verify(snapshot)`` →
    ``verify_hub_custody`` → contract/evidence checks when the corresponding
    document is supplied. ``capture_digest`` is derived from ``doc`` via
    ``capture.capture_digest``; ``captured_at`` is a required parameter —
    the capture document does not carry it (it lives in the capture
    record), so an honest receipt cannot derive it. Raises only
    :class:`RunnerError` (this module's own argument contract),
    :class:`capture.CaptureError` and :class:`drift.DriftError` (the
    underlying engines' argument contracts — tooling bugs, fix the caller).
    """
    if not isinstance(manifest, dict):
        _fail('runner_manifest_bad_type',
              'manifest: expected a validated manifest mapping')
    if not isinstance(phase, str) or phase not in drift.PHASES:
        _fail('runner_input_bad_phase',
              f'phase: {phase!r} is not one of {sorted(drift.PHASES)}')
    snapshot = capture.parse_snapshot(doc)
    drift_report = drift.verify(manifest, snapshot, phase)
    custody_verdict = verify_hub_custody(manifest, doc)
    contract_verdict = (None if active_contract is None
                        else verify_consumer_contract(
                            manifest, active_contract))
    evidence_verdict = (None if evidence_files is None
                        else verify_evidence_policy(
                            manifest, evidence_files))
    return build_receipt(
        manifest, drift_report, custody_verdict,
        contract_verdict, evidence_verdict,
        capture.capture_digest(doc), captured_at)