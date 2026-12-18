"""M11 / P1 node-facing ceremony entry — the re-baseline CLI.

Grounded on the P1 implementation plan
(``.agent/execplans/PLAN_m11_p1_ceremony_cli_20261218.md``) and the M11
runbook DRAFT (``.agent/execplans/EXECPLAN_stg_baseline_m11_ceremony_
20261218.md``), prerequisite P1: the merged package is pure modules only;
the proven ceremony flow lived in the temporary M7b dry-run scripts. This
module productizes that flow as a reviewed, sha-pinnable CLI:

    capture document -> assembled baseline -> candidate manifest -> diff
    -> terminal receipt -> ceremony evidence (phase carried).

Honest boundaries:

- PURE and deterministic: no cluster I/O, file-only; sorted-key JSON and
  YAML output — same inputs produce byte-identical artifacts. Inputs are
  never mutated.
- ``assemble_baseline`` is the ported M7b assembly (``m7b_dryrun.py:267-
  297`` derivation logic): frozen constants (a single reviewed records
  file) + the live capture document. Missing/frozen-constant violations
  raise :class:`AssemblyError`.
- Exit codes are honest and distinct: ``0`` terminal verdict OK, ``1``
  HALT verdict (a real result, recorded as HALT — never converted by a
  waiver), ``2`` tooling/argument error. The two are never conflated.
- Unsupsplied contract/evidence slots stay ``provided: false`` — never a
  silent pass (baseline_runner contract).
- The CLI does NOT sign or freeze the baseline. Freezing baseline
  authority #2 (runbook Phase 5) is the owner's step; this CLI produces
  the candidate + receipt + evidence for that owner decision.
- ``ceremony_evidence.json`` carries the verification phase: the receipt
  schema does not bind it (README "Terminal receipt" M11 note).

Usage (owner, euid-0; the assistant never runs this on the node):

    python ceremony_cli.py --capture-doc PATH --frozen-records PATH \
        --captured-at TS --source-sha SHA40 --phase PHASE --out-dir PATH \
        [--active-contract PATH] [--evidence-files PATH]

    python ceremony_cli.py --capture-doc PATH --captured-at TS \
        --phase PHASE --out-dir PATH --manifest PATH --verify-only
"""

import argparse
import copy
import datetime
import json
import os
import re
import sys

import yaml

import baseline_runner
import capture
import drift
import loader

CAPTURE_DOC_FLAG = '--capture-doc'

_SHA40_RE = re.compile(r'^[0-9a-f]{40}$')
# Digits are an explicit [0-9] class, mirroring capture.py's frozen
# policy ("unicode-digit forms are rejected HERE, not deferred to the
# loader gate"): reviewer-D round-2 D-2. Shape alone is not calendar
# validity — _validate_common additionally parses the timestamp.
_CANONICAL_TS_RE = re.compile(
    r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$')

#: Keys the frozen-records file must carry (P1 plan; the committed real
#: record is reviewed separately). ``supersedes`` is optional (defaults
#: to None for the first re-baseline).
FROZEN_REQUIRED_KEYS = frozenset({
    'registry', 'renderer', 'cohort', 'successor', 'infra_deployments',
    'statefulsets', 'hub_name', 'hub_claim', 'hub_security', 'leaves',
    'proof_types', 'databases', 'migration_jobs',
    'media_abort_active_digest', 'additive_rule', 'contract_streams',
    'contract_consumer_pairs', 'review', 'revision',
})

#: The actor roster derivation is engine-side frozen knowledge:
#: actor = gateway + leaves (operator_retirement.py:1437).
_GATEWAY_ROLE = 'gateway'


class AssemblyError(Exception):
    """Frozen-records contract or capture-document structure violation."""


class _ToolError(Exception):
    """Any condition that must surface as exit code 2 (tooling error)."""


def _fail(what, message):
    raise _ToolError(f'{what}: {message}')


# ---------------------------------------------------------------------------
# Baseline assembly (ported M7b derivation; pure)
# ---------------------------------------------------------------------------

def _frozen_list(frozen, key):
    value = frozen[key]
    if not isinstance(value, list) or any(not isinstance(x, str)
                                          for x in value):
        raise AssemblyError(f'frozen.{key}: expected a list of strings')
    return list(value)


def _workload_index(doc, list_key):
    value = doc.get(list_key)
    if not isinstance(value, dict) or not isinstance(value.get('items'),
                                                     list):
        raise AssemblyError(f'capture doc: expected {list_key}.items list')
    index = {}
    for item in value['items']:
        if isinstance(item, dict) and isinstance(item.get('metadata'),
                                                  dict):
            name = item['metadata'].get('name')
            if isinstance(name, str):
                index[name] = item
    return index


def _hub_pv(doc, claim):
    value = doc.get('pvcs')
    if not isinstance(value, dict) or not isinstance(value.get('items'),
                                                     list):
        raise AssemblyError('capture doc: expected pvcs.items list')
    for item in value['items']:
        if not isinstance(item, dict):
            continue
        metadata = item.get('metadata')
        if isinstance(metadata, dict) and metadata.get('name') == claim:
            spec = item.get('spec')
            volume = spec.get('volumeName') if isinstance(spec, dict) \
                else None
            if isinstance(volume, str) and volume:
                return volume
            raise AssemblyError(
                f'hub claim PVC {claim!r}: missing spec.volumeName')
    raise AssemblyError(f'hub claim PVC {claim!r}: not present in doc')


def _live_registry_bare(doc, registry):
    bare = set()
    for list_key in ('deployments', 'statefulsets'):
        value = doc.get(list_key)
        items = value.get('items', []) if isinstance(value, dict) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            spec = item.get('spec')
            template = spec.get('template') if isinstance(spec, dict) \
                else None
            pod = template.get('spec') if isinstance(template, dict) \
                else None
            containers = pod.get('containers', []) if isinstance(pod, dict) \
                else []
            for container in containers:
                image = container.get('image') if isinstance(container,
                                                             dict) else None
                if isinstance(image, str) and image.startswith(registry):
                    bare.add(image[len(registry):].split(':')[0]
                             .split('@')[0])
    return bare


def _streams_subjects_durables(streams, pairs):
    ssd = {stream: {} for stream in streams}
    for pair in pairs:
        if (not isinstance(pair, list) or len(pair) != 2
                or not all(isinstance(x, str) for x in pair)):
            raise AssemblyError(
                'frozen.contract_consumer_pairs: expected [stream, '
                'durable] string pairs')
        ssd.setdefault(pair[0], {})[pair[1]] = {}
    return ssd


def assemble_baseline(doc, frozen):
    """Assemble the baseline classification record from doc + frozen data.

    Pure port of the M7b assembly (``m7b_dryrun.py:267-297``): the frozen
    constants supply the names/pins/contract data, the live capture
    document supplies the derived values (hub PV binding, live image
    roster). Raises :class:`AssemblyError` on frozen-contract or doc
    structure violations; inputs are never mutated. The optional
    ``lifecycle_overrides`` frozen key is passed through verbatim
    (defensive copy); capture owns its shape validation.
    """
    if not isinstance(doc, dict) or not isinstance(frozen, dict):
        raise AssemblyError('expected a capture document mapping and a '
                            'frozen records mapping')
    missing = sorted(FROZEN_REQUIRED_KEYS - set(frozen))
    if missing:
        raise AssemblyError(
            'frozen records: missing required keys: ' + ', '.join(missing))

    cohort = _frozen_list(frozen, 'cohort')
    successor = _frozen_list(frozen, 'successor')
    infra_deployments = _frozen_list(frozen, 'infra_deployments')
    statefulsets = _frozen_list(frozen, 'statefulsets')
    leaves = _frozen_list(frozen, 'leaves')
    proof_types = _frozen_list(frozen, 'proof_types')
    databases = _frozen_list(frozen, 'databases')
    streams = _frozen_list(frozen, 'contract_streams')

    deployments = _workload_index(doc, 'deployments')
    sts = _workload_index(doc, 'statefulsets')
    for name in cohort + successor + infra_deployments:
        if name not in deployments:
            raise AssemblyError(f'capture doc: deployment {name!r} not '
                                'present')
    for name in statefulsets:
        if name not in sts:
            raise AssemblyError(f'capture doc: StatefulSet {name!r} not '
                                'present')
    for leaf in leaves:
        if ('voice-' + leaf) not in deployments:
            raise AssemblyError(f'capture doc: deployment for leaf '
                                f'{leaf!r} not present')

    hub_name = frozen['hub_name']
    hub_claim = frozen['hub_claim']
    if not isinstance(hub_name, str) or not hub_name:
        raise AssemblyError('frozen.hub_name: expected a non-empty string')
    if not isinstance(hub_claim, str) or not hub_claim:
        raise AssemblyError('frozen.hub_claim: expected a non-empty string')
    hub_security = frozen['hub_security']
    if not isinstance(hub_security, dict):
        raise AssemblyError('frozen.hub_security: expected a mapping')
    hub_pv = _hub_pv(doc, hub_claim)

    registry = frozen['registry']
    renderer = frozen['renderer']
    if not isinstance(registry, str) or not registry:
        raise AssemblyError('frozen.registry: expected a non-empty string')
    if not isinstance(renderer, str) or not renderer:
        raise AssemblyError('frozen.renderer: expected a non-empty string')
    image_roster = sorted(_live_registry_bare(doc, registry) | {renderer})

    actor_roster = [_GATEWAY_ROLE] + leaves
    leaf_roster = list(leaves)
    review = frozen['review']
    if (not isinstance(review, dict)
            or not {'reviewer', 'evidence', 'gis_provenance_ref'}
            <= set(review)):
        raise AssemblyError('frozen.review: expected reviewer/evidence/'
                            'gis_provenance_ref keys')
    revision = frozen['revision']
    if isinstance(revision, bool) or not isinstance(revision, int) \
            or revision < 1:
        raise AssemblyError('frozen.revision: expected a positive integer')

    baseline = {
        'cohort': cohort,
        'successor': successor,
        'infra': sorted(infra_deployments + statefulsets),
        'hub': {
            'name': hub_name,
            'claim': hub_claim,
            'pv': hub_pv,
            'security': copy.deepcopy(hub_security),
        },
        'image_roster': image_roster,
        'expected_image_roster_size': len(image_roster),
        'actor_roster': actor_roster,
        'leaf_roster': leaf_roster,
        'proof_requirements': {role: list(proof_types)
                               for role in actor_roster},
        'migration': {
            'databases': databases,
            'jobs': copy.deepcopy(frozen['migration_jobs']),
        },
        'consumer_contract': {
            'digest': frozen['media_abort_active_digest'],
            'streams_subjects_durables':
                _streams_subjects_durables(streams,
                                           frozen['contract_consumer_pairs']),
            'additive_rule': frozen['additive_rule'],
        },
        'evidence_policy': {'retained_files': {}},
        'review': copy.deepcopy(review),
        'revision': revision,
        'supersedes': frozen.get('supersedes', None),
    }
    # Optional frozen key passthrough (reviewer-B round-1 M-4): capture
    # owns the shape validation (classified workload name + exact
    # lifecycle keys); the CLI never interprets the values.
    if 'lifecycle_overrides' in frozen:
        baseline['lifecycle_overrides'] = copy.deepcopy(
            frozen['lifecycle_overrides'])
    return baseline


# ---------------------------------------------------------------------------
# Argument parsing and artifact writing
# ---------------------------------------------------------------------------

def _build_parser():
    parser = argparse.ArgumentParser(
        prog='ceremony_cli.py',
        description='M11 re-baseline ceremony entry (see module docstring;'
                    ' it does not sign or freeze the baseline).')
    parser.add_argument('--capture-doc', required=True,
                        help='raw capture document JSON (wrapped '
                             "{'doc': ...} or bare mapping)")
    parser.add_argument('--frozen-records',
                        help='reviewed frozen records JSON (ceremony mode)')
    parser.add_argument('--captured-at', required=True,
                        help='canonical UTC timestamp (uppercase Z)')
    parser.add_argument('--source-sha', help='40-hex source revision')
    parser.add_argument('--phase', required=True,
                        help='verification phase: ' + '|'.join(
                            sorted(drift.PHASES)))
    parser.add_argument('--out-dir', required=True,
                        help='artifact destination directory')
    parser.add_argument('--active-contract',
                        help='active-contract JSON (receipt contract slot;'
                             ' unsupplied stays provided:false)')
    parser.add_argument('--evidence-files',
                        help='evidence-files JSON (receipt evidence slot;'
                             ' unsupplied stays provided:false)')
    parser.add_argument('--manifest',
                        help='existing manifest YAML (verify-only mode)')
    parser.add_argument('--verify-only', action='store_true',
                        help='verify --manifest against the capture doc '
                             'without regenerating a candidate')
    return parser


def _load_json(path, what):
    try:
        with open(path, encoding='utf-8') as handle:
            return json.load(handle)
    except OSError as exc:
        raise _ToolError(f'{what}: cannot read {path}: {exc}')
    except json.JSONDecodeError as exc:
        raise _ToolError(f'{what}: invalid JSON in {path}: {exc}')


def _unwrap_doc(payload):
    if (isinstance(payload, dict) and 'doc' in payload
            and isinstance(payload['doc'], dict)):
        return payload['doc']
    return payload


def _write_json_artifact(path, value):
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(json.dumps(value, sort_keys=True, indent=2) + '\n')


def _write_yaml_artifact(path, value):
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(yaml.safe_dump(value, sort_keys=True) + '\n')


def _verdict_line(receipt):
    return 'OK' if receipt['ok'] else 'HALT'


def _write_summary(path, mode, phase, receipt):
    verdicts = receipt['verdicts']
    lines = [
        f'mode: {mode}',
        f'phase: {phase}',
        f'verdict: {_verdict_line(receipt)}',
        f'receipt_schema: {receipt["schema"]}',
        f'manifest_revision: {receipt["manifest_revision"]}',
        f'verifier_version: {receipt["verifier_version"]}',
        f'capture_digest: {receipt["provenance"]["capture_digest"]}',
        f'captured_at: {receipt["provenance"]["captured_at"]}',
    ]
    for name in ('drift', 'custody', 'contract', 'evidence'):
        slot = verdicts[name]
        if slot['provided']:
            lines.append(f'{name}: ok={slot["ok"]} '
                         f'findings={len(slot.get("findings", []))}')
        else:
            lines.append(f'{name}: not supplied (provided:false)')
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write('\n'.join(lines) + '\n')


def _write_evidence(path, mode, phase, receipt, capture_digest,
                    captured_at):
    _write_json_artifact(path, {
        'mode': mode,
        'phase': phase,
        'receipt_schema': receipt['schema'],
        'receipt_ok': receipt['ok'],
        'manifest_revision': receipt['manifest_revision'],
        'capture_digest': capture_digest,
        'captured_at': captured_at,
        'verifier_versions': {
            'capture': capture.CAPTURE_VERIFIER_VERSION,
            'drift': drift.DRIFT_VERIFIER_VERSION,
        },
    })


# ---------------------------------------------------------------------------
# Modes
# ---------------------------------------------------------------------------

def _run_ceremony(args):
    if not args.frozen_records:
        raise _ToolError('ceremony mode requires --frozen-records')
    if not args.source_sha:
        raise _ToolError('ceremony mode requires --source-sha')

    frozen = _load_json(args.frozen_records, 'frozen records')
    payload = _load_json(args.capture_doc, 'capture document')
    doc = _unwrap_doc(payload)

    assembled = assemble_baseline(doc, frozen)
    result = capture.capture(doc, assembled, args.captured_at,
                             args.source_sha)
    manifest = result['manifest']

    active_contract = None
    if args.active_contract:
        active_contract = _load_json(args.active_contract,
                                     'active contract')
    evidence_files = None
    if args.evidence_files:
        evidence_files = _load_json(args.evidence_files,
                                    'evidence files')

    receipt = baseline_runner.run(manifest, doc, args.phase,
                                  args.captured_at,
                                  active_contract=active_contract,
                                  evidence_files=evidence_files)

    os.makedirs(args.out_dir, exist_ok=True)
    _write_yaml_artifact(
        os.path.join(args.out_dir, 'candidate_manifest_v1.yaml'), manifest)
    _write_json_artifact(
        os.path.join(args.out_dir, 'baseline_record.json'), {
            'capture_digest': result['capture_digest'],
            'captured_at': args.captured_at,
            'source_sha': args.source_sha,
            'verifier_version': capture.CAPTURE_VERIFIER_VERSION,
            'phase': args.phase,
            'revision': manifest['revision'],
            'supersedes': manifest.get('supersedes', None),
        })
    _write_json_artifact(
        os.path.join(args.out_dir, 'diff.json'),
        {'deltas': result['diff']})
    _write_json_artifact(
        os.path.join(args.out_dir, 'terminal_receipt.json'), receipt)
    _write_evidence(
        os.path.join(args.out_dir, 'ceremony_evidence.json'),
        'ceremony', args.phase, receipt, result['capture_digest'],
        args.captured_at)
    _write_summary(os.path.join(args.out_dir, 'summary.txt'),
                   'ceremony', args.phase, receipt)
    return 0 if receipt['ok'] else 1


def _run_verify_only(args):
    if not args.manifest:
        raise _ToolError('verify-only mode requires --manifest')

    payload = _load_json(args.capture_doc, 'capture document')
    doc = _unwrap_doc(payload)
    try:
        manifest = loader.load_manifest(args.manifest)
    except loader.ManifestError as exc:
        raise _ToolError(str(exc))  # loader message is self-describing

    active_contract = None
    if args.active_contract:
        active_contract = _load_json(args.active_contract,
                                     'active contract')
    evidence_files = None
    if args.evidence_files:
        evidence_files = _load_json(args.evidence_files,
                                    'evidence files')

    receipt = baseline_runner.run(manifest, doc, args.phase,
                                  args.captured_at,
                                  active_contract=active_contract,
                                  evidence_files=evidence_files)

    os.makedirs(args.out_dir, exist_ok=True)
    _write_json_artifact(
        os.path.join(args.out_dir, 'terminal_receipt.json'), receipt)
    _write_evidence(
        os.path.join(args.out_dir, 'ceremony_evidence.json'),
        'verify-only', args.phase, receipt,
        receipt['provenance']['capture_digest'], args.captured_at)
    _write_summary(os.path.join(args.out_dir, 'summary.txt'),
                   'verify-only', args.phase, receipt)
    return 0 if receipt['ok'] else 1


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def _validate_common(args):
    # Flag pairing (reviewer-B round-1 N-2): unpaired flags are tooling
    # errors, never silently ignored.
    if args.verify_only:
        if args.frozen_records:
            raise _ToolError('--verify-only: --frozen-records is not '
                             'used (no regeneration)')
        if args.source_sha:
            raise _ToolError('--verify-only: --source-sha is not used '
                             '(no regeneration)')
    elif args.manifest:
        raise _ToolError('--manifest requires --verify-only')
    # Reviewer-D round-2 D-4: an explicitly supplied empty path is a
    # tooling error, never a silent "not supplied" — an unset shell
    # variable must not silently degrade the owner's invocation.
    for flag, value in (
            ('--capture-doc', args.capture_doc),
            ('--frozen-records', args.frozen_records),
            ('--manifest', args.manifest),
            ('--active-contract', args.active_contract),
            ('--evidence-files', args.evidence_files),
            ('--out-dir', args.out_dir)):
        if value is not None and not value:
            raise _ToolError(f'{flag}: empty value not allowed')
    if args.phase not in drift.PHASES:
        raise _ToolError(
            f'--phase: {args.phase!r} not in '
            + '|'.join(sorted(drift.PHASES)))
    if not _CANONICAL_TS_RE.match(args.captured_at):
        raise _ToolError('--captured-at: expected canonical UTC '
                         'YYYY-MM-DDTHH:MM:SSZ (uppercase Z)')
    # Reviewer-D round-2 D-2: shape is not calendar validity. Without
    # this check, verify-only recorded impossible timestamps
    # (2026-02-30, month 13, hour 25) into receipt provenance with
    # exit 0 — ceremony mode was gated only downstream, by the
    # loader. Mirrors the loader's own calendar validation
    # (loader._check_timestamp).
    try:
        datetime.datetime.fromisoformat(
            args.captured_at.replace('Z', '+00:00'))
    except ValueError as exc:
        raise _ToolError(f'--captured-at: not a real UTC timestamp '
                         f'({exc})')
    if not args.verify_only:
        if not _SHA40_RE.match(args.source_sha or ''):
            raise _ToolError('--source-sha: expected 40 lowercase hex '
                             'characters')


def main(argv=None):
    """CLI entry; returns the exit code (0 OK / 1 HALT / 2 tooling)."""
    try:
        args = _build_parser().parse_args(argv)
        _validate_common(args)
        if args.verify_only:
            return _run_verify_only(args)
        return _run_ceremony(args)
    except SystemExit as exc:  # argparse usage errors
        return exc.code if isinstance(exc.code, int) else 2
    except (AssemblyError, _ToolError) as exc:
        print(f'ceremony_cli: tooling error: {exc}', file=sys.stderr)
        return 2
    except (capture.CaptureError, drift.DriftError,
            baseline_runner.RunnerError) as exc:
        print(f'ceremony_cli: tooling error: {exc}', file=sys.stderr)
        return 2
    except (OSError, ValueError, yaml.YAMLError) as exc:
        print(f'ceremony_cli: tooling error: {exc}', file=sys.stderr)
        return 2
    except Exception as exc:  # reviewer-B round-1 M-1: an unexpected
        # tooling bug must never surface as a verdict (exit 1) or a raw
        # traceback; every non-verdict failure is exit 2.
        print(f'ceremony_cli: tooling error: internal '
              f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 2
    except BaseException as exc:  # reviewer-D round-2 D-1:
        # KeyboardInterrupt (and any other BaseException subclass)
        # escapes `except Exception`; uncaught, it surfaces an
        # out-of-contract exit code (POSIX: 130 for KeyboardInterrupt,
        # 1 for other subclasses — conflated with the HALT verdict)
        # plus a raw traceback, and kills test runners (unittest
        # re-raises KeyboardInterrupt). SystemExit is handled above.
        if isinstance(exc, KeyboardInterrupt):
            print('ceremony_cli: tooling error: interrupted '
                  '(KeyboardInterrupt; no verdict was produced)',
                  file=sys.stderr)
        else:
            print(f'ceremony_cli: tooling error: internal '
                  f'{type(exc).__name__}: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
