"""M6 waiver mechanism — strict anti-sprawl semantics (D-M6-1..11).

Waivers exist ONLY between baseline revisions: they are consumed by
exactly one baseline revision (a waiver is consumed when the next
re-baseline emits ``waivers: []`` — the M7 re-baseline tooling MUST emit an
empty waiver list and the re-baseline diff MUST show every consumed
waiver; D-M6-7). This module is STATELESS: no wall clock is read inside,
no input is mutated, and the explicit tz-aware ``now`` is a required
keyword argument.

The seven mandated rules (ExecPlan "Waiver design (anti-sprawl — all
required)"; audit section C, AUDIT:202-242):

1. consume-on-rebaseline  -> statelessness + purity (D-M6-7)
2. hard cap               -> len(listed) > WAIVER_CAP blocks everything;
                             ALL listed waivers count, expired included
                             (D-M6-2)
3. expiry                 -> expired iff ``now > expiry`` (valid at
                             equality; D-M6-6)
4. narrow scope           -> subject + field_path + the OBSERVED digest
                             pin; EXPECTED never matches — pinning the
                             manifest/expected digest would waive every
                             digest value for the field, i.e. the class
                             waiver audit rule 4 forbids (D-M6-5)
5. data preservation NEVER waivable -> dynamic rejection against
   NEVER_WAIVABLE codes (D-M6-4)
6. waivers cannot admit workloads -> workload_missing/unexpected findings
   carry field=None, structurally unreachable for a non-empty field_path
   waiver (D-M6-11)
7. full visibility        -> the result carries a TOTAL ledger (one entry
   per listed waiver, manifest order) with signer identity carried
   through; signature VERIFICATION is ceremony-side (M11) — the engine
   performs no cryptography (D-M6-8)

Dialect (D-M6-1): mirrors M2 — :class:`WaiverError` for input-contract
violations ONLY (reason tokens ``waiver_input_*`` / ``waiver_bad_*``);
every policy outcome is a verdict in the result dict, never an exception.
Validation is all-or-nothing: a malformed waiver/report/clock anywhere
raises before any verdict is produced.

Digest format note (pins D-M6-5): drift findings carry ``sha256:``-
prefixed digests (``drift._split_image``); loader-validated waiver
digests are BARE 64-lowercase-hex (``loader._HASH64_RE``). Matching
normalizes both sides (strip an optional case-insensitive ``sha256:``
prefix, lowercase).

Honest consequence (recorded, D-M6-5; corrected after review round 1): a
waiver can apply to ANY finding code whose observed value is a bare 64-hex
digest after normalization — ``drift.py`` itself only produces such
observed values for ``drift_digest_mismatch``, but a hand-built report
with, e.g., ``drift_image_mismatch`` carrying a bare 64-hex observed ref
is also waiver-matched (the matching path rejects only via the
never-waivable set, never by code). Waivers against non-never-waivable
codes whose observed values are not digests (replicas, not_ready,
container_set) are well-formed but permanently 'unused': visible in the
ledger and cap-counted, which is the intended anti-sprawl pressure.
"""

import datetime
import re

WAIVER_VERIFIER_VERSION = '1.0.0'

# Hard cap on listed waivers (audit rule 2, D-M6-2): ALL listed waivers
# count toward the cap, expired included — exceeding it blocks the verdict
# and forces a re-baseline (where every waiver dies, D-M6-7).
WAIVER_CAP = 2

# Severity vocabulary mirrors drift.py (kept local to avoid an import
# cycle if a future runner makes drift depend on waivers).
SEVERITY_HALT = 'halt'
SEVERITY_TRACK = 'track'

STATUS_APPLIED = 'applied'
STATUS_EXPIRED = 'expired'
STATUS_UNUSED = 'unused'
STATUS_REJECTED = 'rejected'

REASON_NEVER_WAIVABLE = 'never_waivable'
REASON_CAP_EXCEEDED = 'cap_exceeded'
REASON_WAIVER_REJECTED = 'waiver_rejected'
REASON_WAIVER_CAP_EXCEEDED = 'waiver_cap_exceeded'

_VERDICT_PASS = 'pass'
_VERDICT_HALT = 'halt'
_VERDICT_BLOCKED = 'blocked'

_HASH64_RE = re.compile(r'^[0-9a-f]{64}$')
_SHA256_PREFIX = 'sha256:'

# Audit rule 5 (data preservation) + ExecPlan :527-533 (PVC identity) +
# rule 6 (admission boundary) + manifest-internal contract codes. The two
# prefix rules are fail-closed: codes invented after M6 under those
# prefixes are covered automatically (D-M6-4).
NEVER_WAIVABLE_EXACT = frozenset({
    'drift_namespace_mismatch',
    'drift_pvc_mismatch',
    'drift_workload_missing',
    'drift_unexpected_workload',
    'drift_uid_mismatch',
})
NEVER_WAIVABLE_PREFIXES = ('drift_manifest_', 'drift_marker_')

_WAIVER_KEYS = frozenset({'subject', 'field_path', 'digest', 'expiry',
                          'signer'})
_REPORT_KEYS = frozenset({'ok', 'phase', 'manifest_revision',
                          'verifier_version', 'findings'})
_FINDING_KEYS = frozenset({'code', 'severity', 'workload', 'field',
                           'expected', 'observed'})
_SEVERITIES = frozenset({SEVERITY_HALT, SEVERITY_TRACK})


class WaiverError(Exception):
    """Input-contract violation carrying a stable snake_case reason token."""

    def __init__(self, reason, message):
        super().__init__(message)
        self.reason = reason


def _fail(reason, message):
    raise WaiverError(reason, message)


def _render_keys(keys):
    """Type-safe rendering for error messages (mixed key types must not
    crash sorted())."""
    return sorted(key if isinstance(key, str) else f'<{type(key).__name__}>'
                  for key in keys)


def is_never_waivable(code):
    """True for codes a waiver may NEVER suppress (D-M6-4)."""
    if not isinstance(code, str):
        return True  # fail-closed on garbage codes
    if code.startswith(NEVER_WAIVABLE_PREFIXES):
        return True
    return code in NEVER_WAIVABLE_EXACT


def _normalize_digest(value):
    """Strip an optional case-insensitive ``sha256:`` prefix, lowercase."""
    if len(value) > len(_SHA256_PREFIX) \
            and value[:len(_SHA256_PREFIX)].lower() == _SHA256_PREFIX:
        value = value[len(_SHA256_PREFIX):]
    return value.lower()


def _validate_clock(now):
    if not isinstance(now, datetime.datetime) \
            or now.tzinfo is None or now.utcoffset() is None:
        _fail('waiver_bad_clock',
              'now: expected a tz-aware datetime.datetime')


def _validate_manifest(manifest):
    if not isinstance(manifest, dict):
        _fail('waiver_input_manifest_not_object',
              'manifest: expected a validated manifest mapping')
    if not isinstance(manifest.get('waivers'), list):
        _fail('waiver_input_manifest_bad_waivers',
              'manifest.waivers: expected a list')


def _validate_report(report):
    if not isinstance(report, dict):
        _fail('waiver_input_report_not_object',
              'report: expected a drift.verify report mapping')
    missing = _REPORT_KEYS - set(report)
    if missing:
        _fail('waiver_input_report_missing_field',
              f'report: missing {_render_keys(missing)}')
    if not isinstance(report['findings'], list):
        _fail('waiver_input_report_bad_findings',
              'report.findings: expected a list')


def _validate_finding(finding, index):
    what = f'findings[{index}]'
    if not isinstance(finding, dict):
        _fail('waiver_bad_finding', f'{what}: expected a mapping')
    missing = _FINDING_KEYS - set(finding)
    if missing:
        _fail('waiver_bad_finding',
              f'{what}: missing {_render_keys(missing)}')
    code = finding['code']
    if not isinstance(code, str) or not code:
        _fail('waiver_bad_finding', f'{what}.code: expected a non-empty str')
    # MINOR-1 (review round 1): the isinstance guard must come BEFORE the
    # membership test — an unhashable severity (list/dict) would otherwise
    # leak TypeError from `in _SEVERITIES` instead of WaiverError (D-M6-1
    # promises the dialect raises ONLY WaiverError).
    severity = finding['severity']
    if not isinstance(severity, str) or severity not in _SEVERITIES:
        _fail('waiver_bad_finding',
              f'{what}.severity: expected one of '
              f'{sorted(_SEVERITIES)}, got {severity!r}')
    for key in ('workload', 'field'):
        value = finding[key]
        if value is not None and not isinstance(value, str):
            _fail('waiver_bad_finding',
                  f'{what}.{key}: expected a string or None')


def _validate_waiver(waiver, index):
    what = f'waivers[{index}]'
    if not isinstance(waiver, dict):
        _fail('waiver_bad_waiver_keys', f'{what}: expected a mapping')
    keys = set(waiver)
    if keys != _WAIVER_KEYS:
        _fail('waiver_bad_waiver_keys',
              f'{what}: key mismatch (missing='
              f'{_render_keys(_WAIVER_KEYS - keys)}, extra='
              f'{_render_keys(keys - _WAIVER_KEYS)})')
    for field in ('subject', 'field_path', 'signer'):
        value = waiver[field]
        if not isinstance(value, str) or not value:
            _fail('waiver_bad_waiver_value',
                  f'{what}.{field}: expected a non-empty string')
    digest = waiver['digest']
    if not isinstance(digest, str) or _HASH64_RE.fullmatch(digest) is None:
        _fail('waiver_bad_digest',
              f'{what}.digest: expected bare 64 lowercase hex '
              '(no sha256: prefix)')


def _parse_expiry(value, what):
    try:
        parsed = datetime.datetime.fromisoformat(value)
    except (TypeError, ValueError):
        _fail('waiver_bad_expiry', f'{what}.expiry: not a valid RFC3339 '
                                   'timestamp')
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        _fail('waiver_bad_expiry',
              f'{what}.expiry: must carry a timezone designator')
    return parsed


def _ledger_entry(index, waiver, status, reason):
    return {
        'index': index,
        'subject': waiver['subject'],
        'field_path': waiver['field_path'],
        'digest': waiver['digest'],
        'expiry': waiver['expiry'],
        'signer': waiver['signer'],
        'status': status,
        'reason': reason,
    }


def _blocked_result(report, waivers, ledger, findings, waived, reason):
    return {
        'ok': False,
        'verdict': _VERDICT_BLOCKED,
        'phase': report['phase'],
        'manifest_revision': report['manifest_revision'],
        'waiver_verifier_version': WAIVER_VERIFIER_VERSION,
        'findings': list(findings),
        'waived': list(waived),
        'waivers': ledger,
        'reason': reason,
    }


def evaluate(manifest, report, *, now):
    """Evaluate ``manifest['waivers']`` against a drift report (D-M6-1..11).

    Pure: ``now`` is an explicit tz-aware datetime, inputs are never
    mutated, identical inputs produce identical outputs. Raises ONLY
    :class:`WaiverError` for input-contract violations; every policy
    outcome is a verdict.

    Returns ``{ok, verdict, phase, manifest_revision,
    waiver_verifier_version, findings, waived, waivers, reason}``:
    ``verdict`` is 'pass'/'halt'/'blocked'; ``findings`` are the report
    findings minus the ones suppressed by applied waivers; ``waived``
    mirrors the suppressed findings (report order); ``waivers`` is the
    TOTAL ledger (one entry per listed waiver, manifest order, signer
    carried through); ``reason`` is non-null iff blocked.

    Caller contract (M8 runner, OBS-9 review round 1): the result's
    ``findings`` and ``waived`` lists are fresh, but their elements are
    the SAME finding dict objects as in the input report (no copying) —
    callers must not mutate them.
    """
    _validate_clock(now)
    _validate_manifest(manifest)
    _validate_report(report)

    waivers = manifest['waivers']
    findings = report['findings']
    expiries = []
    for index, waiver in enumerate(waivers):
        _validate_waiver(waiver, index)
        expiries.append(_parse_expiry(waiver['expiry'], f'waivers[{index}]'))
    for index, finding in enumerate(findings):
        _validate_finding(finding, index)

    # Rule 2 (D-M6-2): the cap counts ALL listed waivers, expired
    # included. Exceeding it disables the mechanism entirely — no waiver
    # applies — and forces a re-baseline.
    if len(waivers) > WAIVER_CAP:
        ledger = [_ledger_entry(index, waiver, STATUS_REJECTED,
                                REASON_CAP_EXCEEDED)
                  for index, waiver in enumerate(waivers)]
        return _blocked_result(report, waivers, ledger, findings, [],
                               REASON_WAIVER_CAP_EXCEEDED)

    ledger = []
    waived_ids = set()
    for index, waiver in enumerate(waivers):
        subject = waiver['subject']
        field_path = waiver['field_path']
        # Check order (D-M6-6): (1) never-waivable rejection — the attempt
        # to waive data/identity/admission scope is itself the violation
        # and stays visible even after the waiver would have died;
        # (2) expiry; (3) digest match; (4) unused.
        if any(finding['severity'] == SEVERITY_HALT
               and finding['workload'] == subject
               and finding['field'] == field_path
               and is_never_waivable(finding['code'])
               for finding in findings):
            ledger.append(_ledger_entry(index, waiver, STATUS_REJECTED,
                                        REASON_NEVER_WAIVABLE))
            continue
        if now > expiries[index]:
            ledger.append(_ledger_entry(index, waiver, STATUS_EXPIRED, None))
            continue
        digest = waiver['digest']
        matched = [
            finding for finding in findings
            if id(finding) not in waived_ids
            and finding['severity'] == SEVERITY_HALT
            and finding['workload'] == subject
            and finding['field'] == field_path
            and not is_never_waivable(finding['code'])
            and isinstance(finding['observed'], str)
            and _normalize_digest(finding['observed']) == digest
        ]
        if matched:
            # OBS-7 (review round 1): prune findings already waived by an
            # earlier waiver, so a duplicate waiver finds nothing left and
            # falls 'unused' instead of double-listing the finding.
            waived_ids.update(id(finding) for finding in matched)
            ledger.append(_ledger_entry(index, waiver, STATUS_APPLIED, None))
        else:
            ledger.append(_ledger_entry(index, waiver, STATUS_UNUSED, None))

    # Rule 9 (D-M6-9): rejection blocks the verdict globally; otherwise
    # ok is recomputed from the remaining findings (the report's own ok
    # field is NOT trusted — a contradictory report cannot slip).
    rejected = any(entry['status'] == STATUS_REJECTED for entry in ledger)
    # D-M6-10 (MINOR-4 / OBS-7, review round 1): `waived` mirrors the
    # suppressed findings in REPORT order, each occurrence listed at most
    # once (rebuild from `findings`, not waiver-iteration order).
    waived = [finding for finding in findings if id(finding) in waived_ids]
    remaining = [finding for finding in findings
                 if id(finding) not in waived_ids]
    ok = (not rejected
          and not any(finding['severity'] == SEVERITY_HALT
                      for finding in remaining))
    if rejected:
        verdict, reason = _VERDICT_BLOCKED, REASON_WAIVER_REJECTED
    elif ok:
        verdict, reason = _VERDICT_PASS, None
    else:
        verdict, reason = _VERDICT_HALT, None
    return {
        'ok': ok,
        'verdict': verdict,
        'phase': report['phase'],
        'manifest_revision': report['manifest_revision'],
        'waiver_verifier_version': WAIVER_VERIFIER_VERSION,
        'findings': remaining,
        'waived': waived,
        'waivers': ledger,
        'reason': reason,
    }
