#!/usr/bin/env python3
"""Unit checks for scripts/staging/direct-deploy.py pure helpers (no cluster, no network).

Pins:
  - the canonical release-policy construction against the deployed T''' policy
    sha256, so a drift in the policy contract breaks this test instead of four
    release-policy owners failing closed at startup;
  - tag validation, GHCR repo derivation, catalog shape, and app-container
    resolution (tag/digest image forms, the 'portal' rename, nats-leaf
    sidecar exclusion).

Run: python3 scripts/staging/direct_deploy_test.py
"""
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / 'scripts' / 'staging' / 'direct-deploy.py'

_spec = importlib.util.spec_from_file_location('direct_deploy', TOOL)
direct_deploy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(direct_deploy)

T9 = 'b1d8f7659d486a5ab69d0abd19034bb49c3e83d6'
# Canonical policy.json sha256 for T''' as deployed to voice-staging (R9,
# 2026-12-30); independently computed and cross-checked at deploy time.
DEPLOYED_POLICY_SHA256 = '89bb6e4a28a45ae0a89f037d52eb509919a5ce3e7ced4154e564bd26e8749227'


def test_tag_validation():
    assert direct_deploy.valid_tag(T9)
    assert not direct_deploy.valid_tag('')
    assert not direct_deploy.valid_tag('b1d8f76')
    assert not direct_deploy.valid_tag(T9 + 'x')
    assert not direct_deploy.valid_tag('B1D8F7659D486A5AB69D0ABD19034BB49C3E83D6')
    assert not direct_deploy.valid_tag('0' * 40)


def test_canonical_policy_pins_deployed_digest():
    raw, sha = direct_deploy.canonical_policy(T9)
    assert sha == DEPLOYED_POLICY_SHA256, sha
    policy = json.loads(raw)
    assert policy['schema_version'] == 2
    assert policy['profile'] == 'free-invite-alpha'
    assert policy['source_sha'] == T9
    assert set(policy['capabilities']) == {
        'phone_auth', 'paid', 'mobile_push', 'public_discovery',
        'unfinished_rich_types', 'federation'}
    assert all(state == 'disabled' for state in policy['capabilities'].values())
    assert all(policy['rich_intents'][name] == 'qualified'
               for name in ('text', 'photo', 'video', 'document', 'music'))
    assert all(policy['rich_intents'][name] == 'disabled'
               for name in ('voice', 'sticker', 'gif', 'article', 'location',
                            'video_note', 'send_silent', 'schedule', 'when_online'))
    # Canonical form: sorted keys, compact separators, no ASCII escaping.
    assert raw == json.dumps(policy, sort_keys=True, separators=(',', ':'),
                             ensure_ascii=False)


def test_policy_cm_name():
    assert direct_deploy.policy_cm_name(T9) == 'voice-release-policy-b1d8f7659d48'
    assert direct_deploy.policy_cm_name(
        'f9b7257f6dcbb14d6424e3eeead236b4fd8be130'
    ) == 'voice-release-policy-f9b7257f6dcb'


def test_registry_to_repo():
    assert direct_deploy.registry_to_repo('ghcr.io/poryadok/voiceroot') == \
        'poryadok/voiceroot'
    for bad in ('docker.io/library/nats', 'ghcr.io/', 'https://ghcr.io/x/y',
                'ghcr.io/one-level'):
        try:
            direct_deploy.registry_to_repo(bad)
        except SystemExit:
            pass
        else:
            raise AssertionError('expected failure for registry %r' % bad)


def test_catalog_shape():
    entries = direct_deploy.load_catalog(
        str(ROOT / 'scripts' / 'ci' / 'staging-image-catalog.json'))
    mapping = dict(entries)
    assert len(mapping) == len(entries), 'duplicate service name in catalog'
    assert len(set(deployment for _, deployment in entries)) == len(entries), \
        'duplicate deployment in catalog'
    for service, deployment in (('gateway', 'voice-gateway'),
                                ('auth', 'voice-auth'),
                                ('developer-portal', 'voice-developer-portal'),
                                ('admin', 'voice-admin'),
                                ('web', 'voice-web')):
        assert mapping.get(service) == deployment, (service, mapping.get(service))


def test_app_container_resolution():
    registry = 'ghcr.io/poryadok/voiceroot'
    # Tag form; the docker.io nats-leaf sidecar must never match.
    containers = [
        {'name': 'nats-leaf', 'image': 'docker.io/library/nats:2.10'},
        {'name': 'auth',
         'image': '%s/auth:f9b7257f6dcbb14d6424e3eeead236b4fd8be130' % registry},
    ]
    assert direct_deploy.app_container_name(containers, registry, 'auth') == 'auth'
    # Digest form (redeploy of an already-pinned deployment).
    containers = [{'name': 'gateway',
                   'image': '%s/gateway@sha256:%s' % (registry, 'a' * 64)}]
    assert direct_deploy.app_container_name(containers, registry, 'gateway') == 'gateway'
    # The developer-portal image runs under container name 'portal'.
    containers = [{'name': 'portal',
                   'image': '%s/developer-portal:abc123' % registry}]
    assert direct_deploy.app_container_name(
        containers, registry, 'developer-portal') == 'portal'
    # No match -> None (callers fail closed).
    containers = [{'name': 'nats-leaf', 'image': 'docker.io/library/nats:2.10'}]
    assert direct_deploy.app_container_name(containers, registry, 'auth') is None


def main():
    tests = [
        test_tag_validation,
        test_canonical_policy_pins_deployed_digest,
        test_policy_cm_name,
        test_registry_to_repo,
        test_catalog_shape,
        test_app_container_resolution,
    ]
    for test in tests:
        test()
        print('ok %s' % test.__name__)
    print('ALL OK (%d tests)' % len(tests))
    return 0


if __name__ == '__main__':
    sys.exit(main())