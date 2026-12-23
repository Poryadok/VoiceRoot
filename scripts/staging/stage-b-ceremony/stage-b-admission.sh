set -u
# R1 adaptation (2026-12-23): the alpine chroot /host container no longer exists,
# so this driver now runs DIRECTLY as host root via ssh. /host prefixes stripped
# and chroot removed; the Python body already used host paths and is unchanged
# except BIND_CAPTURE (re-pointed to the post-refresh stage-b-code binding).
echo '=== PLACEMENT PROBE ==='
ls -la /tmp/stage-b-runner.py /var/lib/voice-nats-preservation/stage-b-runner.py 2>&1
sha256sum /tmp/stage-b-runner.py /var/lib/voice-nats-preservation/stage-b-runner.py 2>/dev/null
/usr/bin/python3.13 - <<'PY'
"""Stage-B admission: place runner (root-owned), py_compile, then READ-ONLY
admission checks mirroring initial() file-level gates. No cluster mutation."""
import fcntl, hashlib, inspect, json, os, py_compile, stat, sys, traceback
from pathlib import Path

ROOT = Path('/var/lib/voice-nats-preservation')
CAP = ROOT / 'stage-b-code'
base = ROOT / 'rollout-0e2be62a3326'
installed = ROOT / 'installed'
RUNNER_SHA = 'f1db539f6c7dc64bc0b305df90e07ee3ca60e7d2c2f1161a22401b73c86aea25'

P_CKPT_TERM = 'bfa1426b858a4cb9c367dc7ec81a3418b194a75985542899b6e932d2056f86c2'
P_ACTIVE    = 'e9d46f0aa438cc5142fb48a363aa0286d3ff71e09736c431665133a36fa54fbf'
P_COMPAT    = '36d7e663535c86ff3624b559596db58e5f692d767d5357440d24366f8b58d8a4'
P_SNAPSHOT  = '157ae4eb5f7b78ded15a2caf5e9eea27f335e3d72a38be0c173f69297a632c56'
P_PROG      = '96965ef71b1f0e787caa20646e9023d804e4736184fd3dd1a84bddc43973c3a9'
P_BLOCKED   = '790a980a0f53a031ca1688f7e9f7535661d9b2fb66fc3efe16feda332d5f2fbd'
P_ACL       = 'c654efe8952603ee85c75f368960528517dea3f39d29b598102186105c5a1e87'
BIND_CAPTURE   = '350d654235cd799ecbda3eeb49157613143ad7508d9a5c07a9bcb39de3322439'
BIND_INSTALLED = '78f5532cfc06766e5482caf402a6a0d30c7d47255f1fc441a43149132859546b'
BIND_BASE      = '1295ba61d4603a18790c33cfb9b12ae5e3d337c799d9853bd0fca3a80cc00c20'

def sha_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for c in iter(lambda: f.read(1 << 20), b''):
            h.update(c)
    return h.hexdigest()

out = {'checks': {}, 'errors': [], 'notes': []}
def chk(name, ok, detail=None):
    out['checks'][name] = {'ok': bool(ok)}
    if detail is not None:
        out['checks'][name]['detail'] = detail
    if not ok:
        out['errors'].append(name)

# ---- 0. placement (idempotent) ----
src = Path('/tmp/stage-b-runner.py')  # direct host root: /tmp is the host /tmp
dst = ROOT / 'stage-b-runner.py'
try:
    placed = dst.exists() and sha_file(dst) == RUNNER_SHA
    if placed:
        out['notes'].append('runner_already_placed_identical')
    elif src.exists():
        raw = src.read_bytes()
        if hashlib.sha256(raw).hexdigest() != RUNNER_SHA:
            print(json.dumps({'VERDICT': 'PLACEMENT_FAIL', 'src_sha': hashlib.sha256(raw).hexdigest()}, indent=1)); sys.exit(2)
        if dst.exists():
            # ADAPTATION: runner re-adapted (release_policy descriptor injection).
            # Preserve the superseded root-owned copy as immutable history, then place
            # the new candidate. Refuse only if an archive already exists with a
            # different digest (unarchiveable collision).
            old_sha = sha_file(dst)
            arch = ROOT / ('stage-b-runner.py.superseded-' + old_sha)
            if arch.exists():
                if sha_file(arch) != old_sha:
                    print(json.dumps({'VERDICT': 'PLACEMENT_COLLISION', 'error': 'archive_sha_mismatch'}, indent=1)); sys.exit(2)
                dst.unlink()  # stale leftover; history already preserved
            else:
                os.rename(dst, arch)
            out['notes'].append({'runner_superseded': {'old_sha': old_sha, 'archive': str(arch)}})
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb', closefd=False) as s:
            s.write(raw); s.flush(); os.fsync(fd)
        src.unlink()  # remove the pmd-writable tmp copy
    else:
        print(json.dumps({'VERDICT': 'PLACEMENT_FAIL', 'error': 'no runner at tmp or dest'}, indent=1)); sys.exit(2)
    st = dst.lstat()
    chk('runner_placed', sha_file(dst) == RUNNER_SHA and stat.S_IMODE(st.st_mode) == 0o600
        and st.st_uid == 0 and st.st_nlink == 1,
        {'mode': oct(stat.S_IMODE(st.st_mode)), 'uid': st.st_uid, 'sha': sha_file(dst)})
    pyc = Path('/tmp/stage-b-admission.pyc')
    try:
        py_compile.compile(str(dst), cfile=str(pyc), doraise=True)
        chk('runner_py_compile', True)
    finally:
        if pyc.exists():
            pyc.unlink()
except SystemExit:
    raise
except Exception as e:
    print(json.dumps({'VERDICT': 'PLACEMENT_FAIL', 'error': '%s: %s' % (type(e).__name__, str(e)[:200])}, indent=1))
    sys.exit(2)

# ---- 1. wire + code bindings ----
sys.path[:0] = [str(CAP / 'nats-rollout-preservation'), str(CAP / 'nats-known-baseline')]
import importlib.util
spec = importlib.util.spec_from_file_location('stage_b_runner', str(dst))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
mod.wire(CAP)
r, guard = mod.r, mod.guard
import root_cli, transaction, source_authority
from stage_runtime import Kube, HUB, LEAVES, MARKER, NAMESPACE
from controller import Blocked

chk('guard_root', str(guard.ROOT) == str(ROOT), str(guard.ROOT))
chk('operation_identity', r.MEDIA_ABORT_OPERATION == '0e2be62a3326', r.MEDIA_ABORT_OPERATION)
chk('waiver', r.WAIVER == 'CURRENT_STAGING_MESSAGES_AND_CONSUMERS_MAY_BE_LOST_SETUP_RETAINED')
chk('namespace', NAMESPACE == 'voice-staging', NAMESPACE)

bind_cap = r.canonical(root_cli.code_binding(CAP)).decode() if isinstance(root_cli.code_binding(CAP), bytes) else r.canonical(root_cli.code_binding(CAP))
chk('binding_capture', bind_cap == BIND_CAPTURE, bind_cap)
chk('binding_installed_code', root_cli.code_binding(installed / 'code') is not None and
    (r.canonical(root_cli.code_binding(installed / 'code')).hex() if isinstance(r.canonical(root_cli.code_binding(installed / 'code')), bytes) else r.canonical(root_cli.code_binding(installed / 'code'))) == BIND_INSTALLED,
    str(r.canonical(root_cli.code_binding(installed / 'code'))))
chk('equivalence_signatures',
    list(inspect.signature(source_authority.capture_equivalent_master_source).parameters) == ['token', 'run_id', 'source_sha', 'destination']
    and '_equivalent_master_source' in dir(source_authority))

# ---- 2. initial() file-level gates (no marker/fence parts) ----
try:
    original = r.media_abort_snapshot(r.private_bytes(base / 'operator-media-abort-snapshot.json'))
    chk('snapshot_sha', sha_file(base / 'operator-media-abort-snapshot.json') == P_SNAPSHOT)
    current = r.private_bytes(base / 'checkpoint.json')
    chk('checkpoint_terminal', hashlib.sha256(current).hexdigest() == P_CKPT_TERM)
    blocked = r.media_target_failed(base)
    chk('blocked_sha', sha_file(base / 'operator-media-target-blocked.json') == P_BLOCKED)
    chk('blocked_vs_snapshot',
        blocked['migration_jobs'] == original['migration_jobs']
        and blocked['migrations'] == original['migrations']
        and blocked['active_contract'] == original['active_contract'])
    chk('binding_base_code', root_cli.code_binding(base / 'code') is not None and
        (lambda c: c == BIND_BASE if isinstance(c, str) else c.hex() == BIND_BASE)(
            r.canonical(root_cli.code_binding(base / 'code')).decode() if isinstance(r.canonical(root_cli.code_binding(base / 'code')), bytes) else r.canonical(root_cli.code_binding(base / 'code'))))
    out['notes'].append('code_capture_pin=%s' % original['code_capture'])
    nac = installed / 'active-contract.json'
    nac_raw = nac.read_bytes()
    canon = json.dumps(json.loads(nac_raw), sort_keys=True, separators=(',', ':')).encode()
    chk('installed_active_contract', hashlib.sha256(canon).hexdigest() == P_ACTIVE
        and hashlib.sha256(nac_raw).hexdigest() == P_ACTIVE)
    chk('active_release_absent', not (installed / 'active-release.json').exists())
    chk('inbox_empty', not any((installed / 'inbox').iterdir()))
    chk('processing_empty', not any((installed / 'processing').iterdir()))
    chk('inbox_mode', stat.S_IMODE((installed / 'inbox').lstat().st_mode) == 0o1730)
    j = r.media_abort_journal(installed)
    chk('abort_journal_ok', True, {'entries': len(j) if isinstance(j, (list, dict)) else None})
except Exception as e:
    out['errors'].append('initial_gates:%s: %s' % (type(e).__name__, str(e)[:200]))
    out['traceback'] = traceback.format_exc(limit=6)

# ---- 3. reconstruct + cluster read-only ----
kube = Kube()
try:
    stage = transaction.reconstruct(kube, blocked, None)
    names = sorted(stage.snapshots)
    chk('reconstruct_22', len(names) == 22 and HUB in names
        and {'voice-' + s for s in LEAVES} <= set(names),
        {'count': len(names), 'hub_ok': HUB in names,
         'leaves_ok': {'voice-' + s for s in LEAVES} <= set(names)})
    exp = stage.expected
    chk('expected_pins', str(exp['marker_uid']).startswith('cbafb90c')
        and exp['source_claim'] == 'voice-nats-jsdata-d20261014a83c5bdb',
        {'marker_uid': exp['marker_uid'], 'source_claim': exp['source_claim']})
    out['notes'].append('expected=%s' % json.dumps({k: exp[k] for k in sorted(exp) if not isinstance(exp[k], (dict, list))}, sort_keys=True))
    m = kube.get('configmap', MARKER)
    md, mdata = m['metadata'], m.get('data', {})
    # ADAPTATION: pre-stage has been executed; the marker is now owned by the
    # media-target operation (phase rollout-capturing, knownRolloutOperation set).
    # The runner's initial() refreshes the marker from live and validates ownership
    # in exactly this state, so the gate asserts the owned capturing state rather
    # than the stale pre-prestage 'active' state.
    chk('marker_live_prestage_gate',
        md['uid'] == exp['marker_uid'] and mdata.get('phase') == 'rollout-capturing'
        and mdata.get('knownRolloutOperation') == r.MEDIA_ABORT_OPERATION
        and mdata.get('knownBaselineOperation') is None
        and mdata.get('dataPVC') == exp['source_claim'],
        {'uid': md['uid'], 'rv': md['resourceVersion'], 'phase': mdata.get('phase'),
         'dataPVC': mdata.get('dataPVC'), 'knownRolloutOperation': mdata.get('knownRolloutOperation'),
         'keys': sorted(mdata.keys())})
    pvc = kube.get('pvc', exp['source_claim'])
    chk('pvc_bound', pvc.get('status', {}).get('phase') == 'Bound',
        {'uid': pvc['metadata']['uid'], 'phase': pvc.get('status', {}).get('phase')})
    mod.completed_jobs(kube, blocked)
    chk('completed_jobs_16', True, len(blocked['migration_jobs']))
except Exception as e:
    out['errors'].append('cluster_readonly:%s: %s' % (type(e).__name__, str(e)[:200]))
    out['traceback2'] = traceback.format_exc(limit=6)
    diag = getattr(e, 'diagnostic', None)
    if diag is not None:
        out['cluster_readonly_diagnostic'] = diag

# ---- 4. ACL search ----
acl_found = []
acl_names = []
scanned = 0
for root in (Path('/var/lib/voice-nats-preservation'), Path('/home/pmd'), Path('/root'), Path('/etc')):
    if not root.exists():
        continue
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ('node_modules', '.git', '.cache')]
        for fn in filenames:
            p = Path(dirpath) / fn
            try:
                st = p.lstat()
                if not stat.S_ISREG(st.st_mode):
                    continue
                if 'acl' in fn.lower():
                    acl_names.append(str(p))
                if st.st_size > (20 << 20):
                    continue
                scanned += 1
                h = hashlib.sha256()
                with open(p, 'rb') as f:
                    for c in iter(lambda: f.read(1 << 20), b''):
                        h.update(c)
                if h.hexdigest() == P_ACL:
                    acl_found.append(str(p))
            except Exception:
                pass
chk('acl_file_found', bool(acl_found), {'paths': acl_found, 'scanned': scanned})
# runner reads ACL via r.private_bytes(path, 1<<20) (group_read=False):
# uid 0, no group/other bits, nlink 1. Record custody of every match.
acl_custody = []
for p in acl_found:
    st = os.lstat(p)
    acl_custody.append({'path': p, 'uid': st.st_uid, 'mode': oct(stat.S_IMODE(st.st_mode)),
                        'nlink': st.st_nlink,
                        'private_ok': st.st_uid == 0 and not (stat.S_IMODE(st.st_mode) & 0o077)
                        and st.st_nlink == 1})
usable = [c['path'] for c in acl_custody if c['private_ok']]
chk('acl_private_ok', bool(usable), {'usable': usable, 'custody': acl_custody})
out['notes'].append({'acl_named_files': acl_names[:40]})
# also search the snapshot doc for acl-ish keys/values
def walk_acl_keys(o, path=''):
    hits = []
    if isinstance(o, dict):
        for k, v in o.items():
            kp = path + '/' + str(k)
            if 'acl' in str(k).lower():
                hits.append((kp, v if not isinstance(v, (dict, list)) else type(v).__name__))
            hits.extend(walk_acl_keys(v, kp))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            hits.extend(walk_acl_keys(v, path + '/%d' % i))
    elif isinstance(o, str) and ('acl' in o.lower() or o.endswith('.conf') or o.endswith('.cfg')):
        hits.append((path, o))
    return hits
try:
    hits = walk_acl_keys(original)
    out['notes'].append({'snapshot_acl_refs': hits[:30]})
except Exception as e:
    out['errors'].append('snapshot_acl_scan:%s' % e)

# ---- 5. policy.json ----
try:
    pol = installed / 'policy.json'
    doc = json.loads(pol.read_bytes())
    chk('policy_json', pol.exists(), {'size': pol.stat().st_size,
        'mode': oct(stat.S_IMODE(pol.stat().st_mode)), 'top_keys': sorted(doc)[:20]})
except Exception as e:
    out['errors'].append('policy_json:%s: %s' % (type(e).__name__, str(e)[:150]))

# ---- 6. lock custody + stale .next ----
try:
    lk = ROOT / 'known-baseline.lock'
    if lk.exists():
        st = lk.lstat()
        ok = stat.S_ISREG(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600 and st.st_uid == 0
        fd = os.open(lk, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            free = True
        except BlockingIOError:
            free = False
        finally:
            os.close(fd)
        chk('lock_custody', ok and free, {'mode': oct(stat.S_IMODE(st.st_mode)), 'uid': st.st_uid, 'free': free})
    else:
        out['notes'].append('lock_file_absent_will_be_created')
        chk('lock_custody', True, 'absent')
except Exception as e:
    out['errors'].append('lock_custody:%s: %s' % (type(e).__name__, str(e)[:150]))
stale = [str(p) for p in list(base.glob('*.next')) + list(installed.glob('*.next'))
         + list((installed / 'inbox').glob('*.next')) + list((installed / 'processing').glob('*.next'))]
chk('no_stale_next', not stale, stale)

# ---- 7. retained_files pre-existence ----
prefix = r.MEDIA_TARGET_PREFIX
aprefix = r.MEDIA_ABORT_PREFIX
pre_names = ['rollout-before.tar', 'rollout-before-manifest.json', 'copy-checkpoint.json',
             'rollout-backup.cms', 'decrypted-restore.json', 'apply-manifests.json',
             'apply-authorization.json', original['preservation']['archive'],
             aprefix + '-compatibility.md', aprefix + '-snapshot.json', aprefix + '-progress.json',
             prefix + '-blocked.json']
missing = {}
for n in pre_names:
    p = base / n
    if not p.exists():
        missing[n] = 'MISSING'
chk('retained_preexisting', not missing, missing or {'count': len(pre_names)})
chk('compat_sha', (base / (aprefix + '-compatibility.md')).exists()
    and sha_file(base / (aprefix + '-compatibility.md')) == P_COMPAT)

# ---- verdict ----
verdict = 'ADMITTED' if not out['errors'] else 'ADMIT_FAIL'
out['VERDICT'] = verdict
print(json.dumps(out, indent=1, default=str))
sys.exit(0 if verdict == 'ADMITTED' else 3)
PY
echo '===ADMISSION-DONE==='