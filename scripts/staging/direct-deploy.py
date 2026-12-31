#!/usr/bin/env python3
"""Direct STAGING redeploy of an existing voice-staging stack (owner-approved fast path).

Legitimized from the R9 recovery deploy of T''' b1d8f7659d48 (2026-12-30, TT
comments c74/c75 owner waiver of the CIRUN ceremony). This is NOT the regular
deploy path: the regular path is the Staging deploy workflow /
scripts/staging/render-and-apply.sh with migrations. Use this tool only for a
data-preserving image re-pin of an already-provisioned stack when the owner
explicitly approves it and the approval is recorded in the task tracker.

Phases (all fail-closed, idempotent):
  preflight : validate tag, load catalog + digests, require the gateway
              match-squad CA secret, baseline snapshot of replicas/images.
  nats hub  : resume voice-nats-pvc-candidate on its EXISTING PVC (scale to 1
              only when 0), wait Ready + voice-nats endpoints non-empty.
  CM ensure : ensure voice-release-policy-<tag12> holds the canonical policy
              for the tag (create-immutable / verify-identical; never clobber).
  spec      : atomic per-deployment strategic patch: image for every catalog
              service; release-policy re-pin (auth/notification/realtime/user)
              bound to image+CM+sha in ONE patch; gateway match-squad CA trust.
  scale     : p3-principal-jwks + catalog deployments scaled to 1 if at 0.
  verify    : rollout status, pod-spec image vs pin (pod spec, NOT
              containerStatuses), pod health excluding one-shot jobs, gateway
              /health via ClusterIP; honest DEPLOY_RESULT=SUCCESS/INCOMPLETE.

What it never does:
  - never touches volumes/PVCs/NATS data or /var/lib/voice-nats-preservation;
    the NATS hub is only resumed on its existing PVC;
  - never runs migrations (scripts/staging/apply-migrate-jobs.sh is separate;
    check `git diff <last-sha>..<new-sha> -- src/backend/migrations/` first);
  - never deletes, patches, or clobbers a ConfigMap (immutable CM, refuse-clobber);
  - never bumps nats-leaf sidecars (docker.io/library/nats) or voice-federation
    (not in the catalog);
  - never leaves a half-bound release-policy: a missing owner volume or a
    mismatching existing CM aborts before any mutation.

Runbook: deploy/staging/README.md, section "Direct redeploy fast path (owner-approved)".
"""
import argparse
import base64
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

NS = 'voice-staging'
NATS_HUB_DEPLOYMENT = 'voice-nats-pvc-candidate'
NATS_SERVICE = 'voice-nats'
P3_JWKS_DEPLOYMENT = 'voice-p3-principal-jwks'
GATEWAY_DEPLOYMENT = 'voice-gateway'
GATEWAY_SERVICE = 'voice-gateway'
GATEWAY_CA_SECRET = 'voice-matchmaking-principal-jwks-ca'
GATEWAY_CA_ENV = 'GATEWAY_MATCH_SQUAD_MEMBER_TLS_CA_FILE'
GATEWAY_CA_VOLUME = 'match-squad-ca'
GATEWAY_CA_MOUNT = '/etc/voice/match-squad/ca'
GATEWAY_CA_FILE = GATEWAY_CA_MOUNT + '/ca.crt'
RELEASE_POLICY_VOLUME = 'release-policy'
RELEASE_POLICY_KEY = 'policy.json'
# The four deployments whose containers mount and verify the release policy.
RELEASE_POLICY_OWNERS = ('auth', 'notification', 'realtime', 'user')
# 24th GHCR image: CI infra (stack lock), never deployed to the cluster.
CONFIG_RENDERER_SERVICE = 'nats-hub-config-renderer'
ROLLOUT_TIMEOUT = '600s'
P3_ROLLOUT_TIMEOUT = '120s'
FLAP_RESTART_THRESHOLD = 5

# Canonical release-policy contract. Mirrors
# scripts/staging/nats-rollout-preservation/staging_release_policy_prepare.py
# (staging_descriptor) and release_policy_wiring.py; pinned against the
# deployed T''' digest by scripts/staging/direct_deploy_test.py.
POLICY_PROFILE = 'free-invite-alpha'
POLICY_CAPABILITIES = ('federation', 'mobile_push', 'paid', 'phone_auth',
                       'public_discovery', 'unfinished_rich_types')
POLICY_BASELINE_INTENTS = ('document', 'music', 'photo', 'text', 'video')
POLICY_RESTRICTED_INTENTS = ('article', 'gif', 'location', 'schedule',
                             'send_silent', 'sticker', 'voice', 'video_note',
                             'when_online')

MANIFEST_ACCEPT = ('application/vnd.oci.image.index.v1+json,'
                   'application/vnd.docker.distribution.manifest.list.v2+json,'
                   'application/vnd.docker.distribution.manifest.v2+json')


def fail(msg):
    print('DEPLOY_FAIL ' + msg)
    sys.exit(1)


# ---------------------------------------------------------------- pure helpers

def valid_tag(tag):
    return (isinstance(tag, str) and tag != '0' * 40
            and re.fullmatch(r'[a-f0-9]{40}', tag) is not None)


def canonical_policy(tag):
    """Return (policy.json bytes, sha256 hex) for a candidate tag.

    schema_version 2, profile free-invite-alpha, all capabilities disabled,
    baseline intents qualified, restricted intents disabled, source_sha = tag.
    """
    policy = {
        'schema_version': 2,
        'profile': POLICY_PROFILE,
        'source_sha': tag,
        'capabilities': {name: 'disabled' for name in POLICY_CAPABILITIES},
        'rich_intents': {**{name: 'qualified' for name in POLICY_BASELINE_INTENTS},
                         **{name: 'disabled' for name in POLICY_RESTRICTED_INTENTS}},
    }
    raw = json.dumps(policy, sort_keys=True, separators=(',', ':'),
                     ensure_ascii=False)
    return raw, hashlib.sha256(raw.encode('utf-8')).hexdigest()


def policy_cm_name(tag):
    return 'voice-release-policy-' + tag[:12]


def registry_to_repo(registry):
    """ghcr.io/<org>/<repo> -> <org>/<repo> for GHCR token scope and API paths."""
    if not registry.startswith('ghcr.io/'):
        fail('registry %r is not a GHCR registry; this tool resolves GHCR digests only'
             % registry)
    repo = registry[len('ghcr.io/'):]
    if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*(?:/[A-Za-z0-9][A-Za-z0-9._-]*)+',
                    repo) is None:
        fail('cannot derive GHCR repo path from registry %r' % registry)
    return repo


def app_container_name(containers, registry, service):
    """Name of the app container whose image is <registry>/<service>[:tag|@digest].

    Matches on the image path, not the container name: the developer-portal
    deployment runs its image under container name 'portal'. Sidecars (e.g.
    nats-leaf from docker.io) never match. Returns None when absent.
    """
    prefix = registry + '/' + service
    for container in containers:
        image = container.get('image', '')
        if (image == prefix or image.startswith(prefix + ':')
                or image.startswith(prefix + '@')):
            return container.get('name')
    return None


def load_catalog(path):
    """Return [(service_name, deployment), ...] from the CI image catalog."""
    if not os.path.isfile(path):
        fail('catalog not found: %s (pass --catalog PATH; on the staging node '
             'copy scripts/ci/staging-image-catalog.json alongside this script)'
             % path)
    with open(path, encoding='utf-8') as handle:
        catalog = json.load(handle)
    entries = []
    seen = set()
    for image in catalog.get('images', []):
        name, deployment = image.get('name'), image.get('deployment')
        if not name or not deployment:
            fail('catalog entry missing name/deployment: %r' % image)
        if deployment in seen:
            fail('catalog has duplicate deployment %s' % deployment)
        seen.add(deployment)
        entries.append((name, deployment))
    if not entries:
        fail('catalog %s has no images' % path)
    return entries


# ---------------------------------------------------------------- GHCR digests

def ghcr_basic_auth(repo_root):
    """Optional gh login token for private packages; anonymous pull works public."""
    gh = shutil.which('gh')
    if not gh:
        return None
    try:
        result = subprocess.run([gh, 'auth', 'token'], capture_output=True,
                                text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    token = result.stdout.strip() if result.returncode == 0 else ''
    if not token:
        return None
    username = repo_root.split('/')[0]
    return base64.b64encode((username + ':' + token).encode()).decode()


def resolve_digest(registry, service, tag, basic_auth):
    repo = registry_to_repo(registry) + '/' + service
    request = urllib.request.Request(
        'https://ghcr.io/token?scope=repository:%s:pull' % repo)
    if basic_auth:
        request.add_header('Authorization', 'Basic ' + basic_auth)
    with urllib.request.urlopen(request, timeout=30) as response:
        token = json.loads(response.read())['token']
    request = urllib.request.Request(
        'https://ghcr.io/v2/%s/manifests/%s' % (repo, tag), method='HEAD')
    request.add_header('Authorization', 'Bearer ' + token)
    request.add_header('Accept', MANIFEST_ACCEPT)
    with urllib.request.urlopen(request, timeout=30) as response:
        digest = response.headers.get('Docker-Content-Digest', '')
    if not digest.startswith('sha256:'):
        fail('no valid Docker-Content-Digest for %s@%s: %r'
             % (service, tag, digest))
    return '%s/%s@%s' % (registry, service, digest)


def resolve_all(registry, tag, services, basic_auth):
    digests, errors = {}, {}
    for service in services:
        try:
            digests[service] = resolve_digest(registry, service, tag, basic_auth)
            print('  %-26s %s' % (service, digests[service].split('@sha256:')[1][:16]))
        except Exception as error:  # noqa: BLE001 - report every image, fail at the end
            errors[service] = str(error)
            print('  %-26s ERROR %s' % (service, error), file=sys.stderr)
    return digests, errors


def load_digests(path, registry, required):
    with open(path, encoding='utf-8') as handle:
        digests = json.load(handle)
    problems = []
    for service in required:
        ref = digests.get(service, '')
        prefix = registry + '/' + service + '@sha256:'
        if not ref.startswith(prefix):
            problems.append('%s: %r (want prefix %s)' % (service, ref, prefix))
    if problems:
        fail('digests file %s invalid:\n  %s' % (path, '\n  '.join(problems)))
    return digests


# ---------------------------------------------------------------- kubectl

class Kubectl:
    def __init__(self, argv):
        self.argv = list(argv) + ['-n', NS]

    def run(self, *args, check=True):
        cmd = self.argv + list(args)
        result = subprocess.run(cmd, capture_output=True, text=True,
                                encoding='utf-8', errors='replace')
        if check and result.returncode != 0:
            fail('command failed: %s\n  rc=%d\n  stdout=%s\n  stderr=%s'
                 % (' '.join(cmd), result.returncode,
                    result.stdout.strip()[:500], result.stderr.strip()[:500]))
        return result

    def json(self, *args):
        return json.loads(self.run(*(args + ('-o', 'json'))).stdout)

    def get(self, kind, name):
        return self.json('get', kind, name)


# ---------------------------------------------------------------- phases

def baseline_snapshot(kube, registry, deployments):
    """Read-only: current replicas and app images; aborts on missing deployments."""
    doc = kube.run('get', 'deployments', '-o', 'json', check=False)
    if doc.returncode != 0:
        fail('cannot list deployments in %s (cluster reachable? kubectl command correct?)'
             % NS)
    current = {item['metadata']['name']: item
               for item in json.loads(doc.stdout).get('items') or []}
    missing = [d for d in deployments if d not in current]
    if missing:
        fail('catalog deployment(s) missing from the cluster: %s; this fast path '
             'redeploys an existing stack, it does not provision one'
             % ', '.join(missing))
    for deployment in deployments:
        spec = current[deployment]['spec']
        images = [c.get('image', '')
                  for c in (spec.get('template', {}).get('spec', {})
                            .get('containers') or [])
                  if (c.get('image') or '').startswith(registry + '/')]
        print('  baseline %-28s replicas=%s %s'
              % (deployment, spec.get('replicas'), ', '.join(images)))


def resume_nats_hub(kube, timeout):
    hub = kube.run('get', 'deployment', NATS_HUB_DEPLOYMENT, '-o', 'json',
                   check=False)
    if hub.returncode != 0:
        fail('NATS hub deployment %s not found' % NATS_HUB_DEPLOYMENT)
    spec = json.loads(hub.stdout)['spec']
    claim = ''
    for volume in (spec.get('template', {}).get('spec', {}).get('volumes') or []):
        claim = (volume.get('persistentVolumeClaim') or {}).get('claimName') or ''
        if claim:
            break
    print('NATS hub %s data PVC: %s (existing PVC only; never created, resized, or deleted)'
          % (NATS_HUB_DEPLOYMENT, claim or '(none found - check manually)'))
    if spec.get('replicas', 1) == 0:
        kube.run('scale', 'deployment', NATS_HUB_DEPLOYMENT, '--replicas=1')
    kube.run('rollout', 'status', 'deployment/' + NATS_HUB_DEPLOYMENT,
             '--timeout=' + timeout)
    endpoints = kube.run('get', 'endpoints', NATS_SERVICE, '-o', 'json',
                         check=False)
    addresses = []
    if endpoints.returncode == 0:
        for subset in json.loads(endpoints.stdout).get('subsets') or []:
            addresses += [a.get('ip') for a in subset.get('addresses') or []]
    if not addresses:
        fail('service %s has no endpoints after hub rollout' % NATS_SERVICE)
    print('NATS hub Ready; %s endpoints: %s' % (NATS_SERVICE, ', '.join(addresses)))


def check_release_policy_cm(kube, tag, create):
    """Create or verify the immutable release-policy CM for the tag.

    An existing CM with different bytes aborts the deploy; the CM is never
    deleted, patched, or clobbered. Created via `kubectl create` (not apply,
    which would add a last-applied annotation the byte-identical readback
    rejects), then verified with the same checks as the ceremony readback.
    """
    raw, sha = canonical_policy(tag)
    name = policy_cm_name(tag)
    live = kube.run('get', 'configmap', name, '-o', 'json', check=False)
    if live.returncode == 0:
        current = json.loads(live.stdout)
        meta = current.get('metadata') or {}
        data = (current.get('data') or {}).get(RELEASE_POLICY_KEY)
        if (current.get('immutable') is not True or data != raw
                or meta.get('annotations') or meta.get('labels')):
            fail('release-policy CM %s exists but is not the canonical policy for %s '
                 '(requires immutable=true, byte-identical policy.json, no '
                 'annotations/labels); refusing to touch it - use the full ceremony '
                 'instead' % (name, tag))
        print('release-policy CM present and canonical: %s (policy sha256 %s)'
              % (name, sha))
        return sha
    if not create:
        fail('release-policy CM %s missing; nothing to verify' % name)
    manifest = {
        'apiVersion': 'v1',
        'kind': 'ConfigMap',
        'metadata': {'name': name, 'namespace': NS},
        'immutable': True,
        'data': {RELEASE_POLICY_KEY: raw},
    }
    handle, path = tempfile.mkstemp(prefix='voice-release-policy-', suffix='.json')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8', newline='') as out:
            json.dump(manifest, out, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False)
        created = kube.run('create', '-f', path)
        print('created release-policy CM: %s' % created.stdout.strip())
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    live = kube.get('configmap', name)
    meta = live.get('metadata') or {}
    live_raw = (live.get('data') or {}).get(RELEASE_POLICY_KEY)
    checks = {
        'immutable': live.get('immutable') is True,
        'name': meta.get('name') == name,
        'namespace': meta.get('namespace') == NS,
        'no_annotations': not meta.get('annotations'),
        'no_labels': not meta.get('labels'),
        'policy_identical': live_raw == raw,
        'policy_sha256': hashlib.sha256(
            (live_raw or '').encode('utf-8')).hexdigest() == sha,
    }
    bad = [key for key, ok in checks.items() if not ok]
    if bad:
        fail('release-policy CM %s readback verification failed: %s'
             % (name, ', '.join(bad)))
    print('release-policy CM verified: %s policy sha256 %s' % (name, sha))
    return sha


def verify_readback(kube, deployment, container, ref, service, cm_name, policy_sha):
    live = kube.get('deployment', deployment)
    pod_spec = live['spec']['template']['spec']
    containers = {c.get('name'): c for c in pod_spec.get('containers') or []}
    got = containers.get(container, {})
    if got.get('image') != ref:
        fail('readback image mismatch %s: want %s got %s'
             % (deployment, ref, got.get('image')))
    if service in RELEASE_POLICY_OWNERS:
        env = {e.get('name'): e.get('value')
               for e in got.get('env') or []}
        if env.get('VOICE_RELEASE_POLICY_SHA256') != policy_sha:
            fail('readback release-policy sha mismatch %s' % deployment)
        volumes = {v.get('name'): v for v in pod_spec.get('volumes') or []}
        bound = ((volumes.get(RELEASE_POLICY_VOLUME) or {}).get('configMap')
                 or {}).get('name')
        if bound != cm_name:
            fail('readback release-policy CM mismatch %s: bound=%s want=%s'
                 % (deployment, bound, cm_name))


def apply_specs(kube, entries, digests, registry, cm_name, policy_sha):
    """Atomic per-deployment strategic patches (image + policy + CA trust)."""
    for service, deployment in entries:
        live = kube.get('deployment', deployment)
        pod_spec = live['spec']['template']['spec']
        containers = pod_spec.get('containers') or []
        container = app_container_name(containers, registry, service)
        if not container:
            fail('deployment %s has no container running %s/%s; refusing to guess '
                 '(catalog/manifest drift?)' % (deployment, registry, service))
        ref = digests.get(service)
        if not ref or '@sha256:' not in ref:
            fail('no digest for service %s' % service)
        container_patch = {'name': container, 'image': ref}
        pod_patch = {'containers': [container_patch]}
        if service in RELEASE_POLICY_OWNERS:
            volumes = {v.get('name') for v in pod_spec.get('volumes') or []}
            if RELEASE_POLICY_VOLUME not in volumes:
                fail('deployment %s (release-policy owner %s) has no %s volume; the '
                     'owners must be policy-wired before this fast path can run - '
                     'use the full ceremony instead'
                     % (deployment, service, RELEASE_POLICY_VOLUME))
            container_patch['env'] = [{'name': 'VOICE_RELEASE_POLICY_SHA256',
                                       'value': policy_sha}]
            pod_patch['volumes'] = [{
                'name': RELEASE_POLICY_VOLUME,
                'configMap': {'name': cm_name, 'defaultMode': 420,
                              'items': [{'key': RELEASE_POLICY_KEY,
                                         'path': RELEASE_POLICY_KEY}]}}]
        if deployment == GATEWAY_DEPLOYMENT:
            # Converge to the reviewed match-squad CA trust contract
            # (deploy/staging/gateway-deployment.yaml). The CA secret is
            # required to exist by preflight (fail-closed).
            container_patch['env'] = container_patch.get('env', []) + [
                {'name': GATEWAY_CA_ENV, 'value': GATEWAY_CA_FILE}]
            container_patch['volumeMounts'] = [
                {'name': GATEWAY_CA_VOLUME, 'mountPath': GATEWAY_CA_MOUNT,
                 'readOnly': True}]
            pod_patch['volumes'] = pod_patch.get('volumes', []) + [{
                'name': GATEWAY_CA_VOLUME,
                'secret': {'secretName': GATEWAY_CA_SECRET, 'defaultMode': 288,
                           'items': [{'key': 'ca.crt', 'path': 'ca.crt'}]}}]
        patch = {'spec': {'template': {'spec': pod_patch}}}
        kube.run('patch', 'deployment', deployment, '--type', 'strategic',
                 '-p', json.dumps(patch, separators=(',', ':')))
        verify_readback(kube, deployment, container, ref, service, cm_name,
                        policy_sha)
        print('patched %-28s %s' % (deployment, ref.split('@sha256:')[1][:16]))


def scale_up(kube, deployments):
    """Scale scaled-to-zero deployments back to 1 (no-op when already running)."""
    for deployment in deployments:
        live = kube.get('deployment', deployment)
        if live['spec'].get('replicas', 1) == 0:
            kube.run('scale', 'deployment', deployment, '--replicas=1')
            print('scaled %s -> 1' % deployment)


def verify(kube, entries, digests, registry, rollout_timeout):
    failures = []
    ordered = ([NATS_HUB_DEPLOYMENT, P3_JWKS_DEPLOYMENT]
               + [deployment for _, deployment in entries])
    for deployment in ordered:
        result = kube.run('rollout', 'status', 'deployment/' + deployment,
                          '--timeout=' + rollout_timeout, check=False)
        ok = result.returncode == 0
        print('rollout %-28s %s' % (deployment, 'OK' if ok else 'FAIL'))
        if not ok:
            failures.append('rollout %s: %s'
                            % (deployment, (result.stderr or result.stdout).strip()[:200]))

    pods = kube.get('pods').get('items') or []
    pods_by_deployment = {}
    running_ready = 0
    total = 0
    not_ready = []
    flapping = []
    for pod in pods:
        name = pod['metadata']['name']
        status = pod.get('status') or {}
        phase = status.get('phase')
        if 'bootstrap' in name or phase == 'Succeeded':
            continue  # one-shot NATS bootstrap / migration jobs
        containers = status.get('containerStatuses') or []
        restarts = sum(c.get('restartCount', 0) for c in containers)
        if name.startswith('voice-') and restarts >= FLAP_RESTART_THRESHOLD:
            flapping.append((name, restarts))
        if not (name.startswith('voice-') or 'nats-exporter' in name):
            continue
        total += 1
        ready = bool(containers) and all(c.get('ready') for c in containers)
        if phase == 'Running' and ready:
            running_ready += 1
            continue
        reasons = []
        for container in containers:
            state = container.get('state') or {}
            for key in ('waiting', 'terminated'):
                entry = state.get(key)
                if entry:
                    reasons.append('%s=%s' % (key, entry.get('reason')))
            last = (container.get('lastState') or {}).get('terminated')
            if last:
                reasons.append('lastTerminated=%s' % last.get('reason'))
        not_ready.append((name, phase, ready, ','.join(reasons) or 'not-ready'))
        for service, deployment in entries:
            if name.startswith(deployment + '-'):
                pods_by_deployment.setdefault(deployment, pod)

    # Pod spec, not containerStatuses[].image: the latter can lag a rollout.
    for service, deployment in entries:
        pod = pods_by_deployment.get(deployment)
        if pod is None:
            failures.append('no running pod for %s' % deployment)
            print('%-28s NO RUNNING POD' % deployment)
            continue
        spec_containers = pod.get('spec', {}).get('containers') or []
        container = app_container_name(spec_containers, registry, service)
        image = next((c.get('image') for c in spec_containers
                      if c.get('name') == container), None)
        ok = image == digests.get(service)
        print('%-28s spec-pinned=%s %s' % (deployment, ok, image))
        if not ok:
            failures.append('pod spec pin mismatch %s: want %s got %s'
                            % (deployment, digests.get(service), image))

    service = kube.run('get', 'service', GATEWAY_SERVICE, '-o', 'json',
                       check=False)
    if service.returncode == 0:
        spec = json.loads(service.stdout)['spec']
        ip = spec.get('clusterIP')
        port = (spec.get('ports') or [{}])[0].get('port')
        if ip and port and ip != 'None':
            url = 'http://%s:%s/health' % (ip, port)
            try:
                with urllib.request.urlopen(url, timeout=8) as response:
                    code = response.getcode()
                print('gateway %s -> HTTP %s' % (url, code))
                if code != 200:
                    failures.append('gateway /health returned %s' % code)
            except urllib.error.HTTPError as error:
                print('gateway %s -> HTTP %s' % (url, error.code))
                failures.append('gateway /health returned %s' % error.code)
            except urllib.error.URLError as error:
                print('WARN gateway %s unreachable from here (%s); expected when '
                      'not running on the cluster node' % (url, error.reason))

    events = kube.run('get', 'events', '--field-selector', 'type=Warning',
                      '--sort-by=.lastTimestamp', check=False)
    if events.returncode == 0 and events.stdout.strip():
        print('--- recent warning events ---')
        for line in events.stdout.strip().splitlines()[-8:]:
            print(line)

    print('pods: %d/%d voice-related Running+Ready' % (running_ready, total))
    for item in not_ready:
        print('  NOT-READY %s phase=%s ready=%s %s' % item)
    if flapping:
        print('WARN pods with restarts>=%d (compare against the infra baseline '
              'before reacting): %s' % (FLAP_RESTART_THRESHOLD, flapping))
    if failures:
        for item in failures:
            print(' FAIL %s' % item)
        print('DEPLOY_RESULT=INCOMPLETE failures=%d not_ready_pods=%d'
              % (len(failures), len(not_ready)))
        return False
    print('DEPLOY_RESULT=SUCCESS all rollouts complete, pod specs pinned, '
          'all voice pods Running+Ready')
    return True


# ---------------------------------------------------------------- entrypoint

def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Owner-approved direct redeploy of the voice-staging stack '
                    'to one CI-built git SHA (digest-pinned, data-preserving). '
                    'Runbook: deploy/staging/README.md.')
    parser.add_argument('--tag', required=True,
                        help='full 40-hex git SHA to deploy (the CI image tag)')
    parser.add_argument('--digests',
                        help='pre-resolved JSON map {service: image@sha256:...}; '
                             'resolved from GHCR when omitted')
    parser.add_argument('--resolve-only', action='store_true',
                        help='resolve GHCR digests and exit; no cluster access')
    parser.add_argument('--out',
                        help='output path for --resolve-only (default '
                             'staging-image-digests-<tag12>.json)')
    parser.add_argument('--verify-only', action='store_true',
                        help='verify the live cluster against the digest map; '
                             'no mutations')
    parser.add_argument('--catalog',
                        help='image catalog JSON (default: repo '
                             'scripts/ci/staging-image-catalog.json relative to '
                             'this script)')
    parser.add_argument('--registry',
                        help='GHCR registry (default: $VOICE_IMAGE_REGISTRY or '
                             'ghcr.io/poryadok/voiceroot)')
    parser.add_argument('--kubectl',
                        help='kubectl command (default: $KUBECTL or kubectl); on '
                             'the staging node use "/usr/local/bin/k3s kubectl"')
    parser.add_argument('--timeout', default=ROLLOUT_TIMEOUT,
                        help='rollout status timeout (default 600s)')
    args = parser.parse_args(argv)

    if not valid_tag(args.tag):
        fail('--tag must be a full 40-hex git SHA, got %r' % args.tag)
    registry = (args.registry or os.environ.get('VOICE_IMAGE_REGISTRY')
                or 'ghcr.io/poryadok/voiceroot')
    registry_to_repo(registry)  # validate early
    repo_root = os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))
    catalog_path = args.catalog or os.path.join(
        repo_root, 'scripts', 'ci', 'staging-image-catalog.json')
    entries = load_catalog(catalog_path)
    services = [name for name, _ in entries] + [CONFIG_RENDERER_SERVICE]

    basic_auth = ghcr_basic_auth(registry_to_repo(registry))
    if args.resolve_only:
        digests, errors = resolve_all(registry, args.tag, services, basic_auth)
        missing = [name for name, _ in entries if name not in digests]
        if missing:
            fail('could not resolve digests for: %s (errors: %s)'
                 % (', '.join(missing), json.dumps(errors)))
        if CONFIG_RENDERER_SERVICE not in digests:
            print('WARN %s digest unresolved (CI infra image; not deployed)'
                  % CONFIG_RENDERER_SERVICE)
        out = args.out or ('staging-image-digests-%s.json' % args.tag[:12])
        with open(out, 'w', encoding='utf-8') as handle:
            json.dump(digests, handle, indent=2, sort_keys=True)
        print('wrote %s (%d services)' % (out, len(digests)))
        return 0

    if args.digests:
        digests = load_digests(args.digests, registry,
                               [name for name, _ in entries])
    else:
        print('resolving GHCR digests for %s ...' % args.tag)
        digests, errors = resolve_all(registry, args.tag, services, basic_auth)
        missing = [name for name, _ in entries if name not in digests]
        if missing:
            fail('digest resolution failed for: %s (errors: %s)'
                 % (', '.join(missing), json.dumps(errors)))
        if CONFIG_RENDERER_SERVICE not in digests:
            print('WARN %s digest unresolved (CI infra image; not deployed)'
                  % CONFIG_RENDERER_SERVICE)

    kube = Kubectl(shlex.split(args.kubectl or os.environ.get('KUBECTL')
                               or 'kubectl'))
    deployments = [deployment for _, deployment in entries]
    print('=== preflight: tag=%s registry=%s namespace=%s catalog=%d ==='
          % (args.tag, registry, NS, len(entries)))
    baseline_snapshot(kube, registry, deployments)

    secret = kube.run('get', 'secret', GATEWAY_CA_SECRET, '-o', 'json',
                      check=False)
    if secret.returncode != 0:
        fail('gateway match-squad CA secret %s missing; refusing to deploy '
             '(fail-closed)' % GATEWAY_CA_SECRET)
    if 'ca.crt' not in (json.loads(secret.stdout).get('data') or {}):
        fail('gateway CA secret %s lacks ca.crt' % GATEWAY_CA_SECRET)
    print('gateway match-squad CA secret present (ca.crt)')

    cm_name = policy_cm_name(args.tag)
    if args.verify_only:
        print('=== verify-only: no mutations ===')
        policy_sha = check_release_policy_cm(kube, args.tag, create=False)
        ok = verify(kube, entries, digests, registry, args.timeout)
        return 0 if ok else 1

    print('=== release-policy CM ===')
    policy_sha = check_release_policy_cm(kube, args.tag, create=True)
    print('=== NATS hub (existing PVC only) ===')
    resume_nats_hub(kube, args.timeout)
    print('=== spec patches (atomic per deployment) ===')
    apply_specs(kube, entries, digests, registry, cm_name, policy_sha)
    print('=== scale up ===')
    scale_up(kube, [P3_JWKS_DEPLOYMENT] + deployments)
    print('=== verify ===')
    ok = verify(kube, entries, digests, registry, args.timeout)
    if ok:
        print('T=%s deployed to %s' % (args.tag, NS))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())