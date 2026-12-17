"""M6 waiver-mechanism suite — strict anti-sprawl semantics (RED-first).

Milestone M6 (ExecPlan "M6 implementation plan", decisions D-M6-1..11;
requirements: ExecPlan "Waiver design (anti-sprawl — all required)" +
audit section C AUDIT:202-242 + Detailed Steps item 8). The suite pins the
seven mandated rules against ``waivers.evaluate(manifest, report, *, now)``:

1. consume-on-rebaseline (engine statelessness + purity, D-M6-7),
2. hard cap (all listed waivers counted, D-M6-2),
3. expiry (strict ``now > expiry``, valid at equality, D-M6-6),
4. narrow scope (subject + field_path + OBSERVED digest pin, expected
   never matches — pinning expected would be the forbidden class waiver,
   D-M6-5),
5. data-preservation NEVER waivable (dynamic rejection, D-M6-4) — the
   mandated negative "data constraint is not waivable",
6. waivers cannot admit workloads (field=None findings are structurally
   unreachable for a waiver) — the mandated negative, D-M6-11,
7. full visibility (total ledger, signer carried, every output lists it,
   D-M6-10).

Dialect (D-M6-1): ``WaiverError`` for input-contract violations ONLY;
every policy outcome is a verdict in the result dict, never an exception.
drift.py/loader.py are untouched: this suite imports drift/drift_test only
as READ-ONLY fixtures and for the end-to-end composition tests.

Hygiene: zero cluster-count literals (the go-forward literal-free suite
convention of M4/M5 applies here too, including comments).
"""

import copy
import datetime
import unittest

import drift
import drift_test
import waivers

NOW = datetime.datetime(2026, 12, 17, 12, 0, 0, tzinfo=datetime.timezone.utc)
VALID_EXPIRY = '2027-01-01T00:00:00Z'
EXPIRED_EXPIRY = '2026-01-01T00:00:00Z'
EQUALITY_EXPIRY = '2026-12-17T12:00:00Z'      # exactly NOW
JUST_PAST_EXPIRY = '2026-12-17T11:59:59Z'     # one second before NOW

RESULT_KEYS = {
    'ok', 'verdict', 'phase', 'manifest_revision', 'waiver_verifier_version',
    'findings', 'waived', 'waivers', 'reason',
}
LEDGER_KEYS = {
    'index', 'subject', 'field_path', 'digest', 'expiry', 'signer',
    'status', 'reason',
}


# ---------------------------------------------------------------------------
# Fixture helpers. All pure: every call builds fresh objects.
# ---------------------------------------------------------------------------

def make_finding(code, severity='halt', workload=None, field=None,
                 expected=None, observed=None):
    return {
        'code': code,
        'severity': severity,
        'workload': workload,
        'field': field,
        'expected': expected,
        'observed': observed,
    }


def digest_finding(workload='voice-admin', observed='b' * 64,
                   expected='a' * 64, severity='halt'):
    """A drift_digest_mismatch finding with prefixed digests (drift shape)."""
    return make_finding(
        'drift_digest_mismatch', severity, workload, 'digest',
        expected='sha256:' + expected, observed='sha256:' + observed)


def pvc_finding(workload='voice-clickhouse', field='claimName',
                observed='data-voice-clickhouse-0-drift'):
    return make_finding(
        'drift_pvc_mismatch', 'halt', workload, field,
        expected='data-voice-clickhouse-0', observed=observed)


def make_report(findings):
    return {
        'ok': not any(f['severity'] == 'halt' for f in findings),
        'phase': 'steady',
        'manifest_revision': 1,
        'verifier_version': '1.0.0',
        'findings': findings,
    }


def make_waiver(subject='voice-admin', field_path='digest', digest='b' * 64,
                expiry=VALID_EXPIRY, signer='owner'):
    return {
        'subject': subject,
        'field_path': field_path,
        'digest': digest,
        'expiry': expiry,
        'signer': signer,
    }


def make_manifest(waivers_list):
    return {'waivers': waivers_list}


# ---------------------------------------------------------------------------
# Rule 5 — data-preservation constraints are NEVER waivable (D-M6-4).
# ---------------------------------------------------------------------------

class TestNeverWaivable(unittest.TestCase):

    def test_pvc_waiver_rejected_and_blocks(self):
        # Mandated negative: "data constraint is not waivable".
        finding = pvc_finding()
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-clickhouse',
                                       field_path='claimName',
                                       digest='f' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('blocked', result['verdict'])
        self.assertFalse(result['ok'])
        self.assertEqual('waiver_rejected', result['reason'])
        self.assertEqual('rejected', result['waivers'][0]['status'])
        self.assertEqual('never_waivable', result['waivers'][0]['reason'])
        self.assertEqual([finding], result['findings'])
        self.assertEqual([], result['waived'])

    def test_uid_waiver_rejected(self):
        finding = make_finding('drift_uid_mismatch', 'halt', 'voice-admin',
                               'uid', expected='uid-a', observed='uid-b')
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-admin',
                                       field_path='uid', digest='f' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('blocked', result['verdict'])
        self.assertEqual('rejected', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])

    def test_manifest_roster_waiver_rejected(self):
        finding = make_finding('drift_manifest_image_roster_mismatch', 'halt',
                               'voice-admin', 'image_roster',
                               expected=None, observed='ghost')
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-admin',
                                       field_path='image_roster',
                                       digest='f' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('blocked', result['verdict'])
        self.assertEqual('rejected', result['waivers'][0]['status'])

    def test_rejection_precedes_expiry(self):
        # A policy violation stays visible after the waiver would have died.
        finding = pvc_finding()
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-clickhouse',
                                       field_path='claimName',
                                       digest='f' * 64,
                                       expiry=EXPIRED_EXPIRY)]),
            make_report([finding]), now=NOW)
        self.assertEqual('rejected', result['waivers'][0]['status'])
        self.assertEqual('never_waivable', result['waivers'][0]['reason'])
        self.assertEqual('blocked', result['verdict'])

    def test_future_manifest_codes_are_never_waivable_by_prefix(self):
        # Fail-closed prefix rule: a code invented after M6 is covered.
        finding = make_finding('drift_manifest_brand_new_check', 'halt',
                               'voice-admin', 'anything')
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-admin',
                                       field_path='anything',
                                       digest='f' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('rejected', result['waivers'][0]['status'])
        self.assertEqual('blocked', result['verdict'])

    def test_future_marker_codes_are_never_waivable_by_prefix(self):
        finding = make_finding('drift_marker_brand_new_check', 'halt',
                               'voice-admin', 'anything')
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-admin',
                                       field_path='anything',
                                       digest='f' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('rejected', result['waivers'][0]['status'])

    def test_track_severity_never_waivable_is_unused_not_rejected(self):
        # OBS-6 (review round 1): rejection requires a HALT finding. A
        # never-waivable code at TRACK severity never halts, so there is no
        # violation to reject — the sound asymmetry: the waiver stays
        # 'unused' (cap-counted, ledger-visible), the track finding passes
        # through untouched, and the verdict is 'pass'. This pins that the
        # rejection branch is gated on severity==halt, not on code alone.
        finding = make_finding('drift_pvc_mismatch', 'track', 'voice-redis',
                               'claimName', expected='data-0',
                               observed='data-1')
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-redis',
                                       field_path='claimName',
                                       digest='f' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertTrue(result['ok'])
        self.assertEqual('unused', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])
        self.assertEqual([], result['waived'])


# ---------------------------------------------------------------------------
# Rule 2 — hard cap, counting ALL listed waivers (D-M6-2).
# ---------------------------------------------------------------------------

class TestWaiverCap(unittest.TestCase):

    def test_three_listed_waivers_block_and_apply_nothing(self):
        findings = [
            digest_finding('voice-admin', observed='b' * 64),
            digest_finding('voice-admin', observed='c' * 64),
            digest_finding('voice-analytics', observed='e' * 64),
        ]
        listed = [
            make_waiver('voice-admin', 'digest', 'b' * 64),
            make_waiver('voice-admin', 'digest', 'c' * 64),
            make_waiver('voice-analytics', 'digest', 'e' * 64),
        ]
        result = waivers.evaluate(make_manifest(listed),
                                  make_report(findings), now=NOW)
        self.assertEqual('blocked', result['verdict'])
        self.assertFalse(result['ok'])
        self.assertEqual('waiver_cap_exceeded', result['reason'])
        self.assertEqual(len(listed), len(result['waivers']))
        for entry in result['waivers']:
            self.assertEqual('rejected', entry['status'])
            self.assertEqual('cap_exceeded', entry['reason'])
        # All-or-nothing: nothing suppressed even though every waiver would
        # have matched exactly one finding.
        self.assertEqual(findings, result['findings'])
        self.assertEqual([], result['waived'])

    def test_two_listed_waivers_honored(self):
        findings = [
            digest_finding('voice-admin', observed='b' * 64),
            digest_finding('voice-admin', observed='c' * 64),
        ]
        listed = [
            make_waiver('voice-admin', 'digest', 'b' * 64),
            make_waiver('voice-admin', 'digest', 'c' * 64),
        ]
        result = waivers.evaluate(make_manifest(listed),
                                  make_report(findings), now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertEqual([], result['findings'])
        self.assertEqual(2, len(result['waived']))
        self.assertEqual(2, waivers.WAIVER_CAP)

    def test_cap_counts_expired_waivers(self):
        # Strict anti-sprawl reading: an expired waiver still consumes the
        # cap budget (the alternative — counting only unexpired — was
        # considered and rejected, D-M6-2).
        findings = [digest_finding('voice-admin', observed='b' * 64)]
        listed = [
            make_waiver('voice-admin', 'digest', 'b' * 64),
            make_waiver('voice-admin', 'digest', 'b' * 64),
            make_waiver('voice-admin', 'digest', 'c' * 64,
                        expiry=EXPIRED_EXPIRY),
        ]
        result = waivers.evaluate(make_manifest(listed),
                                  make_report(findings), now=NOW)
        self.assertEqual('blocked', result['verdict'])
        self.assertEqual('waiver_cap_exceeded', result['reason'])


# ---------------------------------------------------------------------------
# Rule 3 — expiry (D-M6-6): expired iff now > expiry.
# ---------------------------------------------------------------------------

class TestExpiry(unittest.TestCase):

    def test_expired_waiver_does_not_apply(self):
        finding = digest_finding()
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='b' * 64,
                                       expiry=EXPIRED_EXPIRY)]),
            make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertFalse(result['ok'])
        self.assertEqual('expired', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])
        self.assertEqual([], result['waived'])

    def test_waiver_valid_at_equality(self):
        # now == expiry is still valid (expiry bounds the instant, strict
        # comparison on one side only).
        finding = digest_finding()
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='b' * 64,
                                       expiry=EQUALITY_EXPIRY)]),
            make_report([finding]), now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertEqual('applied', result['waivers'][0]['status'])

    def test_one_second_past_expiry_is_expired(self):
        finding = digest_finding()
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='b' * 64,
                                       expiry=JUST_PAST_EXPIRY)]),
            make_report([finding]), now=NOW)
        self.assertEqual('expired', result['waivers'][0]['status'])
        self.assertEqual('halt', result['verdict'])


# ---------------------------------------------------------------------------
# Rule 4 — narrow scope: subject + field_path + observed digest pin
# (D-M6-5). Expected NEVER matches.
# ---------------------------------------------------------------------------

class TestMatching(unittest.TestCase):

    def test_digest_waiver_applies_and_passes(self):
        finding = digest_finding()
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='b' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertTrue(result['ok'])
        self.assertIsNone(result['reason'])
        self.assertEqual([], result['findings'])
        self.assertEqual([finding], result['waived'])
        self.assertEqual('applied', result['waivers'][0]['status'])
        self.assertIsNone(result['waivers'][0]['reason'])

    def test_wrong_digest_leaves_finding_and_halts(self):
        finding = digest_finding()
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='c' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertEqual('unused', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])

    def test_expected_digest_never_matches(self):
        # Pinning the manifest/expected digest would waive EVERY digest for
        # the field — the class waiver audit rule 4 forbids. The waiver pins
        # the OBSERVED deviation only.
        finding = digest_finding(observed='b' * 64, expected='a' * 64)
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='a' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertEqual('unused', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])

    def test_normalization_strips_prefix_and_lowercases(self):
        # Findings carry 'sha256:'-prefixed digests (drift._split_image);
        # waiver digests are bare lowercase hex (loader._HASH64_RE).
        finding = make_finding(
            'drift_digest_mismatch', 'halt', 'voice-admin', 'digest',
            expected='sha256:' + 'a' * 64, observed='SHA256:' + 'B' * 64)
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='b' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('applied', result['waivers'][0]['status'])
        self.assertEqual('pass', result['verdict'])

    def test_track_findings_are_never_waived(self):
        # Waivers are evaluated against HALT findings only; track findings
        # pass through untouched and never suppress.
        finding = digest_finding(severity='track')
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='b' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertTrue(result['ok'])
        self.assertEqual('unused', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])
        self.assertEqual([], result['waived'])

    def test_applied_waiver_suppresses_full_match_set(self):
        # All-or-nothing per waiver: every finding in the match set is
        # suppressed together (two containers, same live digest).
        first = digest_finding('voice-admin', observed='b' * 64,
                               expected='a' * 64)
        second = digest_finding('voice-admin', observed='b' * 64,
                                expected='e' * 64)
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='b' * 64)]),
            make_report([first, second]), now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertEqual([], result['findings'])
        self.assertEqual([first, second], result['waived'])

    def test_wrong_subject_does_not_match(self):
        # MINOR-2 (review round 1): the SUBJECT pin is discriminating —
        # a waiver aimed at a different workload, with the right field_path
        # and the right observed digest, must not suppress the finding.
        finding = digest_finding('voice-admin', observed='b' * 64)
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-analytics',
                                       field_path='digest',
                                       digest='b' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertEqual('unused', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])

    def test_wrong_field_does_not_match_among_normalized_ties(self):
        # MINOR-2 (review round 1): the FIELD_PATH pin is discriminating.
        # Two findings whose observed values normalize to the SAME digest
        # but differ in field: a waiver pinning field_path='image' waives
        # ONLY the image finding. (Bare-64-hex observed on an image finding
        # is waiver-reachable per corrected D-M6-5 — _IMAGE_RE admits a
        # digest-only reference; the engine never rejects by code on the
        # matching path.)
        observed = 'b' * 64
        digest_finding_ = make_finding(
            'drift_digest_mismatch', 'halt', 'voice-admin', 'digest',
            expected='sha256:' + 'a' * 64, observed='sha256:' + observed)
        image_finding_ = make_finding(
            'drift_image_mismatch', 'halt', 'voice-admin', 'image',
            expected='ghcr.io/poryadok/voiceroot/admin', observed=observed)
        result = waivers.evaluate(
            make_manifest([make_waiver('voice-admin', 'image', observed)]),
            make_report([digest_finding_, image_finding_]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertEqual('applied', result['waivers'][0]['status'])
        self.assertEqual([digest_finding_], result['findings'])
        self.assertEqual([image_finding_], result['waived'])

    def test_non_string_observed_does_not_match(self):
        # MINOR-3 (review round 1): the isinstance(observed, str) guard is
        # discriminating — a non-string observed value (replicas=3) must not
        # reach _normalize_digest (a removed guard would crash with
        # TypeError, not produce a verdict).
        finding = make_finding('drift_replicas_mismatch', 'halt',
                               'voice-admin', 'replicas',
                               expected=2, observed=3)
        result = waivers.evaluate(
            make_manifest([make_waiver('voice-admin', 'replicas',
                                       'c' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertEqual('unused', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])

    def test_duplicate_waiver_applies_once_then_unused(self):
        # OBS-7 (review round 1): two identical listed waivers (the cap
        # allows it) — the first applies, the second finds nothing left to
        # match and is 'unused'; the waived list carries the finding
        # exactly ONCE (no double-listing).
        finding = digest_finding()
        result = waivers.evaluate(
            make_manifest([make_waiver(digest='b' * 64),
                           make_waiver(digest='b' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertEqual('applied', result['waivers'][0]['status'])
        self.assertEqual('unused', result['waivers'][1]['status'])
        self.assertEqual([finding], result['waived'])
        self.assertEqual([], result['findings'])


# ---------------------------------------------------------------------------
# Rule 6 — waivers cannot admit workloads (D-M6-11).
# ---------------------------------------------------------------------------

class TestAdmissionBoundary(unittest.TestCase):

    def test_unexpected_workload_cannot_be_waived(self):
        # Mandated negative: a waiver aimed at an unexpected workload is
        # structurally unable to match (field=None findings) — the finding
        # stands, the verdict halts, new workloads are manifest changes.
        finding = make_finding('drift_unexpected_workload', 'halt',
                               'voice-newservice', None)
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-newservice',
                                       field_path='image',
                                       digest='b' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertEqual('unused', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])
        self.assertEqual([], result['waived'])

    def test_workload_missing_cannot_be_waived(self):
        finding = make_finding('drift_workload_missing', 'halt',
                               'voice-admin', None)
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-admin',
                                       field_path='replicas',
                                       digest='b' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertEqual('unused', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])

    def test_marker_data_waiver_structurally_unreachable(self):
        # Marker findings carry workload=None: no non-empty waiver subject
        # can ever match them, even on the marker data field.
        finding = make_finding('drift_marker_data_mismatch', 'halt', None,
                               'generation', expected='r20261210a',
                               observed='r20261211a')
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-clickhouse',
                                       field_path='generation',
                                       digest='b' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertEqual('unused', result['waivers'][0]['status'])
        self.assertEqual([finding], result['findings'])

    def test_namespace_waiver_structurally_unreachable(self):
        finding = make_finding('drift_namespace_mismatch', 'halt', None, None,
                               expected='voice-staging', observed='default')
        result = waivers.evaluate(
            make_manifest([make_waiver(subject='voice-staging',
                                       field_path='namespace',
                                       digest='b' * 64)]),
            make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertEqual('unused', result['waivers'][0]['status'])


# ---------------------------------------------------------------------------
# Rule 9 — verdict composition (D-M6-9).
# ---------------------------------------------------------------------------

class TestVerdictComposition(unittest.TestCase):

    def test_rejection_composes_with_applied(self):
        # A rejected waiver blocks the verdict globally, but the honest
        # per-waiver bookkeeping survives: the applied waiver still shows
        # 'applied' and its finding is still suppressed/recorded.
        digest = digest_finding()
        pvc = pvc_finding()
        listed = [
            make_waiver('voice-admin', 'digest', 'b' * 64),
            make_waiver('voice-clickhouse', 'claimName', 'f' * 64),
        ]
        result = waivers.evaluate(make_manifest(listed),
                                  make_report([digest, pvc]), now=NOW)
        self.assertEqual('blocked', result['verdict'])
        self.assertFalse(result['ok'])
        self.assertEqual('waiver_rejected', result['reason'])
        self.assertEqual('applied', result['waivers'][0]['status'])
        self.assertEqual('rejected', result['waivers'][1]['status'])
        self.assertEqual([pvc], result['findings'])
        self.assertEqual([digest], result['waived'])

    def test_pass_without_waivers(self):
        result = waivers.evaluate(make_manifest([]), make_report([]),
                                  now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertTrue(result['ok'])
        self.assertIsNone(result['reason'])
        self.assertEqual([], result['waivers'])

    def test_halt_without_waivers(self):
        finding = digest_finding()
        result = waivers.evaluate(make_manifest([]),
                                  make_report([finding]), now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertFalse(result['ok'])
        self.assertEqual([finding], result['findings'])

    def test_ignores_report_ok_field(self):
        # evaluate recomputes ok from the remaining findings; a
        # self-contradictory report (halt finding + ok=True) cannot slip.
        finding = digest_finding()
        report = make_report([finding])
        report['ok'] = True
        result = waivers.evaluate(make_manifest([]), report, now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertFalse(result['ok'])


# ---------------------------------------------------------------------------
# Rule 1 — consume-on-rebaseline = engine statelessness (D-M6-7).
# ---------------------------------------------------------------------------

class TestPurity(unittest.TestCase):

    def test_evaluate_is_deterministic_and_pure(self):
        manifest = make_manifest([make_waiver()])
        report = make_report([digest_finding()])
        manifest_copy = copy.deepcopy(manifest)
        report_copy = copy.deepcopy(report)
        first = waivers.evaluate(manifest, report, now=NOW)
        second = waivers.evaluate(manifest, report, now=NOW)
        self.assertEqual(first, second)
        self.assertEqual(manifest_copy, manifest)
        self.assertEqual(report_copy, report)

    def test_now_is_required_keyword(self):
        with self.assertRaises(TypeError):
            waivers.evaluate(make_manifest([]), make_report([]))

    def test_naive_clock_rejected(self):
        with self.assertRaises(waivers.WaiverError) as ctx:
            waivers.evaluate(make_manifest([]), make_report([]),
                             now=datetime.datetime(2026, 12, 17))
        self.assertEqual('waiver_bad_clock', ctx.exception.reason)

    def test_non_datetime_clock_rejected(self):
        with self.assertRaises(waivers.WaiverError) as ctx:
            waivers.evaluate(make_manifest([]), make_report([]),
                             now='2026-12-17T12:00:00Z')
        self.assertEqual('waiver_bad_clock', ctx.exception.reason)


# ---------------------------------------------------------------------------
# Rule 7 — full visibility (D-M6-10).
# ---------------------------------------------------------------------------

class TestVisibility(unittest.TestCase):

    def test_result_keys_exact(self):
        result = waivers.evaluate(make_manifest([]), make_report([]),
                                  now=NOW)
        self.assertEqual(RESULT_KEYS, set(result))

    def test_ledger_is_total_ordered_and_carries_signer(self):
        listed = [
            make_waiver('voice-admin', 'digest', 'b' * 64,
                        signer='owner-one'),
            make_waiver('voice-admin', 'replicas', 'c' * 64,
                        signer='owner-two'),
        ]
        result = waivers.evaluate(make_manifest(listed),
                                  make_report([digest_finding()]), now=NOW)
        self.assertEqual(2, len(result['waivers']))
        for index, entry in enumerate(result['waivers']):
            self.assertEqual(LEDGER_KEYS, set(entry))
            self.assertEqual(index, entry['index'])
        self.assertEqual(listed[0]['signer'], result['waivers'][0]['signer'])
        self.assertEqual(listed[1]['signer'], result['waivers'][1]['signer'])
        self.assertEqual(listed[0]['digest'], result['waivers'][0]['digest'])
        self.assertEqual(listed[0]['expiry'], result['waivers'][0]['expiry'])
        self.assertEqual('applied', result['waivers'][0]['status'])
        self.assertEqual('unused', result['waivers'][1]['status'])

    def test_waived_mirrors_suppressed_findings_in_report_order(self):
        first = digest_finding('voice-admin', observed='b' * 64)
        second = digest_finding('voice-analytics', observed='e' * 64)
        result = waivers.evaluate(
            make_manifest([make_waiver('voice-admin', 'digest', 'b' * 64)]),
            make_report([first, second]), now=NOW)
        self.assertEqual([first], result['waived'])
        self.assertEqual([second], result['findings'])

    def test_waived_order_is_report_order_with_multiple_waivers(self):
        # MINOR-4 (review round 1): D-M6-10 pins `waived` to REPORT order.
        # With two applied waivers listed in the REVERSE of report order,
        # a per-waiver extend would list them in waiver order; the result
        # must still be report order.
        first = digest_finding('voice-admin', observed='b' * 64)
        second = digest_finding('voice-analytics', observed='e' * 64)
        result = waivers.evaluate(
            make_manifest([make_waiver('voice-analytics', 'digest',
                                       'e' * 64),
                           make_waiver('voice-admin', 'digest',
                                       'b' * 64)]),
            make_report([first, second]), now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertEqual([first, second], result['waived'])
        self.assertEqual([], result['findings'])


# ---------------------------------------------------------------------------
# Input contract — WaiverError tokens (D-M6-1), all-or-nothing.
# ---------------------------------------------------------------------------

class TestInputContract(unittest.TestCase):

    def _expect_error(self, manifest, report, token, now=NOW):
        with self.assertRaises(waivers.WaiverError) as ctx:
            waivers.evaluate(manifest, report, now=now)
        self.assertEqual(token, ctx.exception.reason)
        self.assertTrue(str(ctx.exception))  # message must not be empty

    def test_manifest_not_object(self):
        for bad in (None, [], 'x', 7):
            with self.subTest(manifest=bad):
                self._expect_error(bad, make_report([]),
                                   'waiver_input_manifest_not_object')

    def test_manifest_missing_or_bad_waivers(self):
        for bad in ({}, {'waivers': 'x'}, {'waivers': None}):
            with self.subTest(manifest=bad):
                self._expect_error(bad, make_report([]),
                                   'waiver_input_manifest_bad_waivers')

    def test_report_not_object(self):
        for bad in (None, [], 'x'):
            with self.subTest(report=bad):
                self._expect_error(make_manifest([]), bad,
                                   'waiver_input_report_not_object')

    def test_report_missing_field(self):
        for key in ('ok', 'phase', 'manifest_revision', 'verifier_version',
                    'findings'):
            with self.subTest(missing=key):
                report = make_report([])
                del report[key]
                self._expect_error(make_manifest([]), report,
                                   'waiver_input_report_missing_field')

    def test_report_findings_not_list(self):
        report = make_report([])
        report['findings'] = 'x'
        self._expect_error(make_manifest([]), report,
                           'waiver_input_report_bad_findings')

    def test_finding_not_mapping(self):
        report = make_report([])
        report['findings'] = ['x']
        self._expect_error(make_manifest([]), report, 'waiver_bad_finding')

    def test_finding_missing_key(self):
        report = make_report([])
        finding = digest_finding()
        del finding['field']
        report['findings'] = [finding]
        self._expect_error(make_manifest([]), report, 'waiver_bad_finding')

    def test_finding_bad_severity(self):
        report = make_report([])
        finding = digest_finding()
        finding['severity'] = 'warn'
        report['findings'] = [finding]
        self._expect_error(make_manifest([]), report, 'waiver_bad_finding')

    def test_finding_unhashable_severity_rejected(self):
        # MINOR-1 (review round 1): a non-string severity must raise
        # WaiverError, NOT leak TypeError. Pre-fix, unhashable list/dict
        # severities leak TypeError from the `severity in _SEVERITIES`
        # frozenset membership test (set is unhashable too but its lookup
        # swallows the hash error, so it is a control here). The added
        # isinstance(severity, str) guard makes the check uniform for every
        # non-string severity — D-M6-1 promises the dialect raises ONLY
        # WaiverError for input-contract violations.
        for bad in ([], {}, set()):
            with self.subTest(severity=type(bad).__name__):
                report = make_report([])
                finding = digest_finding()
                finding['severity'] = bad
                report['findings'] = [finding]
                self._expect_error(make_manifest([]), report,
                                   'waiver_bad_finding')

    def test_finding_empty_code(self):
        report = make_report([])
        finding = digest_finding()
        finding['code'] = ''
        report['findings'] = [finding]
        self._expect_error(make_manifest([]), report, 'waiver_bad_finding')

    def test_waiver_wrong_key_set(self):
        for mutation in ('extra', 'missing'):
            with self.subTest(mutation=mutation):
                listed = [make_waiver()]
                if mutation == 'extra':
                    listed[0]['reason'] = 'x'
                else:
                    del listed[0]['signer']
                self._expect_error(make_manifest(listed), make_report([]),
                                   'waiver_bad_waiver_keys')

    def test_waiver_bad_value(self):
        for field, value in (('subject', ''), ('subject', 42),
                             ('field_path', None), ('signer', '')):
            with self.subTest(field=field, value=value):
                listed = [make_waiver()]
                listed[0][field] = value
                self._expect_error(make_manifest(listed), make_report([]),
                                   'waiver_bad_waiver_value')

    def test_waiver_bad_digest(self):
        for bad in ('sha256:' + 'a' * 64, 'A' * 64, 'a' * 63, 'a' * 65,
                    'g' * 64, ''):
            with self.subTest(digest=bad[:12]):
                listed = [make_waiver(digest=bad)]
                self._expect_error(make_manifest(listed), make_report([]),
                                   'waiver_bad_digest')

    def test_waiver_bad_expiry(self):
        for bad in ('not-a-date', '2027-01-01T00:00:00', '2027-13-01T00:00:00Z'):
            with self.subTest(expiry=bad):
                listed = [make_waiver(expiry=bad)]
                self._expect_error(make_manifest(listed), make_report([]),
                                   'waiver_bad_expiry')

    def test_waiver_error_carries_reason(self):
        error = waivers.WaiverError('token_x', 'message')
        self.assertEqual('token_x', error.reason)
        self.assertEqual('message', str(error))


# ---------------------------------------------------------------------------
# End-to-end composition with the REAL drift engine (read-only fixtures).
# ---------------------------------------------------------------------------

class TestEngineIntegration(unittest.TestCase):

    def _snapshot_with_admin_digest(self, snapshot, digest):
        for entry in snapshot['workloads']:
            if entry['name'] == 'voice-admin':
                entry['containers'][0]['image'] = (
                    'ghcr.io/poryadok/voiceroot/admin@sha256:' + digest)
        return snapshot

    def _snapshot_with_drifted_pvc(self, snapshot):
        for entry in snapshot['workloads']:
            if entry['name'] == 'voice-clickhouse':
                entry['pvc']['claimName'] += '-drift'
        return snapshot

    def test_real_digest_mismatch_waived_end_to_end(self):
        manifest = drift_test.valid_manifest()
        snapshot = self._snapshot_with_admin_digest(
            drift_test._census_snapshot(manifest), 'e' * 64)
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertEqual(['drift_digest_mismatch'],
                         [f['code'] for f in report['findings']])
        self.assertFalse(report['ok'])
        manifest['waivers'] = [make_waiver('voice-admin', 'digest',
                                           'e' * 64)]
        result = waivers.evaluate(manifest, report, now=NOW)
        self.assertEqual('pass', result['verdict'])
        self.assertTrue(result['ok'])
        self.assertEqual([], result['findings'])
        self.assertEqual(1, len(result['waived']))
        self.assertEqual('applied', result['waivers'][0]['status'])

    def test_real_digest_mismatch_without_waiver_halts(self):
        manifest = drift_test.valid_manifest()
        snapshot = self._snapshot_with_admin_digest(
            drift_test._census_snapshot(manifest), 'e' * 64)
        report = drift.verify(manifest, snapshot, 'steady')
        result = waivers.evaluate(manifest, report, now=NOW)
        self.assertEqual('halt', result['verdict'])
        self.assertFalse(result['ok'])
        self.assertEqual(1, len(result['findings']))
        self.assertEqual([], result['waived'])

    def test_real_pvc_drift_not_waivable_end_to_end(self):
        # End-to-end version of the mandated "data constraint is not
        # waivable" negative: a real drift_pvc_mismatch finding + a
        # well-formed waiver aimed at it => rejected + blocked.
        manifest = drift_test.valid_manifest()
        snapshot = self._snapshot_with_drifted_pvc(
            drift_test._census_snapshot(manifest))
        report = drift.verify(manifest, snapshot, 'steady')
        self.assertEqual(['drift_pvc_mismatch'],
                         [f['code'] for f in report['findings']])
        manifest['waivers'] = [make_waiver('voice-clickhouse', 'claimName',
                                           'f' * 64)]
        result = waivers.evaluate(manifest, report, now=NOW)
        self.assertEqual('blocked', result['verdict'])
        self.assertFalse(result['ok'])
        self.assertEqual('rejected', result['waivers'][0]['status'])
        self.assertEqual(1, len(result['findings']))
        self.assertEqual([], result['waived'])


if __name__ == '__main__':
    unittest.main()
