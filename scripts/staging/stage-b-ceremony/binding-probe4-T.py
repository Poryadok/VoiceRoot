#!/usr/bin/env python3
# READ-ONLY probe #4: live cluster census for the Stage-B reconciliation verdict.
# Touches nothing. Run via:
#   docker run --rm --network=host -v /:/host alpine:3 \
#     chroot /host /usr/bin/python3.13 /tmp/binding-probe4-T.py
import json, hashlib, subprocess
from pathlib import Path

ROOT = Path('/var/lib/voice-nats-preservation')
ROLLOUT = ROOT / 'rollout-0e2be62a3326'
KUBE = ['/usr/local/bin/k3s', 'kubectl', '--request-timeout=20s', '-n', 'voice-staging']

def pairs(rows):
    value = {}
    for key, item in rows:
        if key in value:
            raise ValueError('duplicate_key:' + key)
        value[key] = item
    return value

def kget(*args):
    r = subprocess.run(KUBE + list(args), capture_output=True, timeout=60)
    if r.returncode != 0:
        return {'__error__': r.stderr.decode()[:300]}
    return json.loads(r.stdout, object_pairs_hook=pairs)

def kind_list(kind):
    return kget('get', kind, '-o', 'json')

print('=== A: deployments (name / uid / replicas / generation / template-sha8) ===')
deps = kind_list('deployments')
if '__error__' in deps:
    print('  ERROR:', deps['__error__'])
else:
    rows = deps.get('items', [])
    print('  count:', len(rows))
    for row in sorted(rows, key=lambda x: x['metadata']['name']):
        md = row['metadata']
        spec = row.get('spec', {})
        tpl = spec.get('template', {})
        tsha = hashlib.sha256(json.dumps(tpl, sort_keys=True, separators=(',', ':')).encode()).hexdigest()[:8]
        containers = tpl.get('spec', {}).get('containers', [])
        imgs = [c.get('image', '')[:60] for c in containers]
        print('  %-32s uid=%s replicas=%s gen=%s tpl=%s' % (
            md['name'], md['uid'][:8], spec.get('replicas'), md.get('generation'), tsha))
        for i in imgs:
            print('       img:', i)

print()
print('=== B: other resource kinds (names only) ===')
for kind in ('services', 'configmaps', 'networkpolicies', 'ingresses', 'statefulsets', 'jobs', 'secrets'):
    d = kind_list(kind)
    if '__error__' in d:
        print('  %-16s ERROR: %s' % (kind, d['__error__'][:120]))
        continue
    names = sorted(i['metadata']['name'] for i in d.get('items', []))
    print('  %-16s (%d): %s' % (kind, len(names), names))

print()
print('=== C: the three extra T-render deployments — live? ===')
for name in ('voice-gameintegration', 'voice-p3-principal-jwks', 'voice-admin'):
    d = kget('get', 'deployment', name, '-o', 'json')
    if '__error__' in d:
        print('  %-28s ABSENT (%s)' % (name, d['__error__'][:100]))
    else:
        md = d['metadata']
        print('  %-28s PRESENT uid=%s replicas=%s created=%s' % (
            name, md['uid'][:8], d.get('spec', {}).get('replicas'), md.get('creationTimestamp')))
    s = kget('get', 'service', name, '-o', 'json')
    print('      service %-14s %s' % (name, 'ABSENT' if '__error__' in s else 'PRESENT'))

print()
print('=== D: blocked-doc 22 snapshots vs live (uid + replicas + template match) ===')
blocked = json.loads((ROLLOUT / 'operator-media-target-blocked.json').read_bytes(), object_pairs_hook=pairs)
snaps = blocked['context']['snapshots']
deps_live = {i['metadata']['name']: i for i in deps.get('items', [])} if '__error__' not in deps else {}
mismatch = 0
for name in sorted(snaps):
    exp = snaps[name]
    live = deps_live.get(name)
    if live is None:
        print('  %-30s LIVE-MISSING' % name)
        mismatch += 1
        continue
    uid_ok = live['metadata']['uid'] == exp['metadata']['uid']
    rep_ok = live.get('spec', {}).get('replicas', 1) == 0
    tpl_ok = live['spec'].get('template') == exp['spec']['template']
    if not (uid_ok and rep_ok and tpl_ok):
        print('  %-30s MISMATCH uid=%s replicas=%s template=%s' % (name, uid_ok, rep_ok, tpl_ok))
        mismatch += 1
print('  snapshots=%d live-deployments=%d mismatches=%d' % (len(snaps), len(deps_live), mismatch))
extra = sorted(set(deps_live) - set(snaps))
print('  live deployments NOT in snapshots (%d): %s' % (len(extra), extra))

print()
print('=== E: marker configmap ===')
m = kget('get', 'configmap', 'voice-nats-generation', '-o', 'json')
if '__error__' in m:
    print('  ERROR:', m['__error__'][:200])
else:
    print('  data:', json.dumps(m.get('data', {}), sort_keys=True))
    print('  uid:', m['metadata']['uid'][:8], 'rv:', m['metadata']['resourceVersion'])

print()
print('=== F: network policies / ingress detail (normalize live-existence inputs) ===')
for name in ('network-policy-social-privacy-principal', 'network-policy-file-user-principal',
             'network-policy-search-user-projection'):
    d = kget('get', 'networkpolicy', name, '-o', 'json')
    print('  %-45s %s' % (name, 'ABSENT' if '__error__' in d else 'PRESENT uid=' + d['metadata']['uid'][:8]))
ing = kind_list('ingresses')
if '__error__' not in ing:
    for i in ing.get('items', []):
        print('  ingress:', i['metadata']['name'], 'uid=' + i['metadata']['uid'][:8])

print()
print('=== G: installed inbox/processing/active-release (re-verify now) ===')
inst = ROOT / 'installed'
print('  active-release.json exists:', (inst / 'active-release.json').exists())
for nm in ('inbox', 'processing'):
    p = inst / nm
    print('  %-11s exists=%s entries=%s' % (nm, p.exists(), sorted(x.name for x in p.iterdir()) if p.exists() else '-'))
cp = ROLLOUT / 'checkpoint.json'
print('  checkpoint.json sha:', hashlib.sha256(cp.read_bytes()).hexdigest())
print('  build dir:', sorted(x.name for x in (ROLLOUT / 'operator-media-target-build').iterdir()))

print()
print('=== DONE ===')
