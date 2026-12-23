#!/usr/bin/env python3
"""Guarded 13-file stage-b-code refresh: T (c8e0c8c8) binding -> reviewed-master binding.

Generalises the vetted single-file refresh2 machinery to the full refresh set
needed to move the Stage-B captured code from the T-era inventory (canonical
binding ff04a6f7, 87 entries) onto the reviewed-master bytes that the M11
successor ceremony captures.

Exactly THIRTEEN bound files are replaced, plus capture-manifest.json is
rewritten with their new digests. The other 74 manifest entries (including the
bootstrap-renewer binary, source_plan.py at c8cda369 from refresh2, and
nonnats_plan.py at 4ad55bcd) are NOT touched. The 87-entry inventory is
preserved; only the 13 digests change.

The 13 files are the complete set that differs between the node manifest and
the reviewed master tree, and every one of them is byte-identical between the
qualifying capture commit R1 (2ea600401dcc) and current master, so refreshing
to master bytes keeps the capture-equivalence gate (R1..master diff empty over
src/backend + ci.yml + backend-docker-context.txt + staging-image-catalog.json)
satisfied. The two package modules the new bytes import lazily
(gis_prerequisite, staging_gis_material) exist in both T and master and are
imported only inside GIS first-install functions that Stage B never executes;
no new eager dependency is introduced.

Method (identical machinery to refresh2): sha-pinned tar.gz carrier verified
BEFORE any mutation, members read IN MEMORY (no on-disk extraction), each of
the 13 digests cross-checked three ways (carrier bytes vs expected.json vs the
hardcoded TARGETS), compile-checked, full custody pre-checks, manifest identity
gate (87 entries, canonical == OLD_BIND, every target entry == its old digest),
archive-collision check, operation_lock mutual exclusion with the runner,
archive-then-replace with IN-PLACE content writes (inode/uid/gid/mode/nlink
preserved), canonical manifest rewrite, directory fsync, and post-verification
with both an inline custody walk over all 87 entries and the real
root_cli.code_binding. Zero cluster access. Refuses on any mismatch. The real
binding is read back and printed as new_bind_capture for the prepare/apply
--binding argument.
"""
import fcntl
import hashlib
import io
import json
import os
import re
import stat
import sys
import tarfile
from pathlib import Path

ROOT = Path('/var/lib/voice-nats-preservation')
CAP = ROOT / 'stage-b-code'
CODE_PKG = CAP / 'nats-rollout-preservation'
KNOWN_PKG = CAP / 'nats-known-baseline'
MANIFEST = CAP / 'capture-manifest.json'
LOCK = ROOT / 'known-baseline.lock'
# Transfer carrier: sha-pinned tar.gz (13 master files + expected.json), scp'd
# here (pmd-writable), read by root. Members are read in memory only.
CARRIER = Path('/tmp/stage-b-code-refresh3-carrier.tar.gz')
CARRIER_SHA = 'c4bd7eb2ea1da6e72d974d646a64ffd4d0583e473dd992a4d5fae00d66fb0845'

# Binding canonical of the CURRENT (pre-refresh3) manifest: 87 entries with the
# T-era inventory + refresh2's source_plan c8cda369. Gate: refuse unless it
# matches, so the refresh only ever runs from the exact expected node state.
OLD_BIND = 'ff04a6f7cc8216d2a039356607fffb955792460bca5a598a62b851b44e98ecde'
SHA_RE = re.compile(r'^[a-f0-9]{64}$')

# The 13 bound files to refresh: old = node manifest digest, new = reviewed
# master digest (== carrier bytes == expected.json entry). Cross-checked 3 ways.
TARGETS = {
    'nats-known-baseline/stage_runtime.py': {
        'old': '32dbb3e67b53381fde3b85620cc1b4dc30752314dce7b63a10c4b1e99b9ea4f6',
        'new': '58c9cded3b7f16a59146703a814f4e828ac8314070051052fb479dc934de2bf1',
    },
    'nats-rollout-preservation/bridge_root.py': {
        'old': '5115f27f5671f0ecf6694eb8e22c5409a8cb8c4ccd7acceab5b7156ae86f49ef',
        'new': '91076fd929d4840098b74b456f950a61d5f58da00fe399cc42160a218e651c84',
    },
    'nats-rollout-preservation/compiler.py': {
        'old': '15f221046a7b369b7ae0a40f341a3ca6ad841c1740c8a9224d4f853e1cd7f61a',
        'new': '28e96f95a05798ad8a7da59b245ff692ff01d3a6db4cf270e07da6075c4ac7d4',
    },
    'nats-rollout-preservation/errors.py': {
        'old': '11aad5ac1bed06decf4ff9eaef14d2be4a53e372ff423d79097499282a56a45d',
        'new': 'f9f424e780cfb6751f4d8f90eeaae0f654030bf4b53ca8953622178caa793777',
    },
    'nats-rollout-preservation/gis_existing_update.py': {
        'old': '4715e1d8c849c2544afb2b9765f8bae03ca3dda6bc82fa42e44c7cd0909b6992',
        'new': '7ea6f3a8cca4af4b63240aad84cf485cfbd1699b77a636d15e4f25bd87ca8d62',
    },
    'nats-rollout-preservation/installer.py': {
        'old': 'cdb928250af50455bf6c6fb808ac12bf697740892fc15f514bc7b2b80759df67',
        'new': '510f3cd8db2a30f5ffcab59be600d0dbfbf8aa77c085cc52d76835753afc9ef6',
    },
    'nats-rollout-preservation/normalize.py': {
        'old': '9dba1b605a8ab87a60387e8afd438a35a3dde19c4ea44c90d4c89c472349bfc2',
        'new': '1c656874df428291f0eab1a16016142fa3c24865968f66858748d0a2d01689f5',
    },
    'nats-rollout-preservation/operator_retirement.py': {
        'old': 'c6996f02692219ebcc96a500a0f168f53d0774d44e332204bf440452f1447c69',
        'new': '20a1cc851726b10e675b3c0ced9a13b2afe7aebdf0c195cd3eef05357f1bbc8a',
    },
    'nats-rollout-preservation/resource_claim.py': {
        'old': 'de634a03142e4af88b5e92443cc5b056f03b7b8fb3c597b34802b0288667dc77',
        'new': '374e6222025e74e93cbcb6fa3cd60df19fcb586ec81f9d7520f42456786d9e0e',
    },
    'nats-rollout-preservation/root_cli.py': {
        'old': '96d725722f32c7e3b0c9b2888d1dbeece2bcf6ac61bb28888a2a7230cf180ad3',
        'new': 'd529bfa0d49bb49cfe18cfe345ba71028f28f52f4ce1499b14745b950a3c3146',
    },
    'nats-rollout-preservation/runtime_stage.py': {
        'old': '0f169f0eb03063bca7b44f2173ed6d04e0cbbb1ece4e1a5c3194ef51f58bb1c1',
        'new': 'b9fedfdd0a217a1d7c13e11a5a4077a6bae20b33b2e58fe8c7eb01fbc7a4ffdb',
    },
    'nats-rollout-preservation/staging_prerequisites.py': {
        'old': '2606b2987ff7191aab353151d8429ba8871c3332070fda342eb28c5de65e81b8',
        'new': 'a98bbca14a8f3c274658e4dc5260c97718fee81590e373a3550d0d7f413a2989',
    },
    'nats-rollout-preservation/transaction.py': {
        'old': '0d2782b8082eb5ebcce017ed5c3b76211958d5a75b8a6f5ed78cdd74c9d00429',
        'new': 'fad51aff5d7a8d92047e6e1d9a661e3757cf49ba971e252a10459f2a51bad22b',
    },
}

ALLOWED_DIRS = {'nats-known-baseline', 'nats-rollout-preservation'}
EXPECTED_JSON = 'expected.json'

out = {'errors': [], 'notes': [], 'phase': 'pre'}


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for c in iter(lambda: f.read(1 << 20), b''):
            h.update(c)
    return h.hexdigest()


def plain_file_ok(p):
    """Capture-evidence read gate: regular file, not a symlink (content is
    identity-checked by sha afterwards). No uid/mode/parent requirements."""
    try:
        s = p.lstat()
    except FileNotFoundError:
        return False, 'absent: %s' % p
    if stat.S_ISLNK(s.st_mode):
        return False, 'symlink: %s' % p
    if not stat.S_ISREG(s.st_mode):
        return False, 'not regular: %s' % p
    return True, ''


def code_custody_ok(p):
    """Mirror code_binding + public_code_sha for a bound code file: regular
    file, uid 0, no group/other write bits, nlink 1, and every directory from
    p.parent up to and including CAP is uid 0, no write bits, no symlink."""
    try:
        s = p.lstat()
    except FileNotFoundError:
        return False, 'absent: %s' % p
    if stat.S_ISLNK(s.st_mode):
        return False, 'symlink: %s' % p
    if not stat.S_ISREG(s.st_mode):
        return False, 'not regular: %s' % p
    if s.st_uid != 0:
        return False, 'uid!=0: %s uid=%d' % (p, s.st_uid)
    if s.st_mode & 0o022:
        return False, 'write bits: %s mode=%s' % (p, oct(stat.S_IMODE(s.st_mode)))
    if s.st_nlink != 1:
        return False, 'nlink!=1: %s nlink=%d' % (p, s.st_nlink)
    cur = p.parent
    while True:
        try:
            ps = cur.lstat()
        except FileNotFoundError:
            return False, 'parent missing: %s' % cur
        if stat.S_ISLNK(ps.st_mode):
            return False, 'symlink parent: %s' % cur
        if ps.st_uid != 0 or (ps.st_mode & 0o022):
            return False, 'parent custody: %s uid=%d mode=%s' % (cur, ps.st_uid, oct(stat.S_IMODE(ps.st_mode)))
        if cur == CAP:
            break
        if cur == cur.parent:
            return False, 'CAP not reached walking up from %s' % p
        cur = cur.parent
    return True, ''


def norm_name(name):
    """Normalise a tar member name: strip leading './', strip trailing '/'.
    Returns None for absolute/empty names (rejected by the caller)."""
    name = name.replace(os.sep, '/')
    while name.startswith('./'):
        name = name[2:]
    if name.startswith('/'):
        return None
    name = name.rstrip('/')
    return name or None


def pairs_hook(rows):
    value = {}
    for key, item in rows:
        if key in value:
            raise ValueError('duplicate key: %s' % key)
        value[key] = item
    return value


def emit():
    verdict = 'REFRESH_DONE' if not out['errors'] else 'REFRESH_FAIL'
    out['verdict'] = verdict
    print('===REFRESH_BEGIN===')
    print(json.dumps(out, sort_keys=True, indent=1, default=str))
    print('===REFRESH_END===')
    sys.exit(0 if verdict == 'REFRESH_DONE' else 2)


def fail(msg):
    # fail() never returns: emit() prints the verdict and sys.exit()s, so the
    # checks below can be written as a flat, fail-fast sequence.
    out['errors'].append(msg)
    emit()


try:
    # ---- environment gates ----
    if os.geteuid() != 0 or sys.platform != 'linux':
        fail('must run as root on linux (euid=%d platform=%s)' % (os.geteuid(), sys.platform))

    # ---- pre-check 1: carrier is a plain file with the pinned sha ----
    carrier_ok, carrier_why = plain_file_ok(CARRIER)
    if not carrier_ok:
        fail('carrier %s: %s' % (CARRIER, carrier_why))
    carrier_b = CARRIER.read_bytes()
    carrier_sha = sha_bytes(carrier_b)
    if carrier_sha != CARRIER_SHA:
        fail('carrier sha %s != pinned %s' % (carrier_sha, CARRIER_SHA))
    out['notes'].append({'carrier': str(CARRIER), 'sha': carrier_sha, 'bytes': len(carrier_b)})

    # ---- pre-check 2: read carrier members IN MEMORY, verify exact set ----
    files = {}
    dirs = set()
    try:
        tf = tarfile.open(fileobj=io.BytesIO(carrier_b), mode='r:gz')
    except Exception as e:
        fail('carrier is not a readable tar.gz: %s: %s' % (type(e).__name__, e))
    else:
        with tf:
            for mem in tf.getmembers():
                name = norm_name(mem.name)
                if name is None:
                    fail('carrier member absolute/empty name: %r' % mem.name)
                if '..' in name.split('/'):
                    fail('carrier member path traversal: %r' % mem.name)
                if mem.isdir():
                    if name not in ALLOWED_DIRS:
                        fail('unexpected carrier directory: %r' % name)
                    dirs.add(name)
                elif mem.isfile():
                    if name in files:
                        fail('duplicate carrier member: %r' % name)
                    if name != EXPECTED_JSON and name not in TARGETS:
                        fail('unexpected carrier file member: %r' % name)
                    else:
                        files[name] = tf.extractfile(mem).read()
                else:
                    fail('non-regular carrier member (symlink/link/other): %r type=%r' % (name, mem.type))
        missing = sorted((set(TARGETS) | {EXPECTED_JSON}) - set(files))
        if missing:
            fail('carrier missing expected file members: %s' % missing)
        out['notes'].append({'carrier_files': sorted(files), 'carrier_dirs': sorted(dirs)})

    # ---- pre-check 3: expected.json identity + per-file 3-way digest ----
    if EXPECTED_JSON not in files:
        fail('carrier has no expected.json')
    exp_raw = files[EXPECTED_JSON]
    if not (1 <= len(exp_raw) <= (64 << 10)):
        fail('expected.json size out of range: %d' % len(exp_raw))
    try:
        expected = json.loads(exp_raw.decode(), object_pairs_hook=pairs_hook)
    except Exception as e:
        fail('expected.json parse: %s: %s' % (type(e).__name__, e))
    if not isinstance(expected, dict) or set(expected) != set(TARGETS):
        fail('expected.json key set != 13 targets (got %s)'
             % (sorted(expected) if isinstance(expected, dict) else type(expected).__name__))
    for k, v in sorted(expected.items()):
        if not SHA_RE.match(str(v)):
            fail('expected.json value not sha256 hex: %s' % k)
    new_bytes = {}
    for rel, t in sorted(TARGETS.items()):
        if rel not in files:
            fail('carrier missing target file: %s' % rel)
        b = files[rel]
        got = sha_bytes(b)
        # 3-way cross-check: carrier bytes vs expected.json vs TARGETS new
        if got != expected[rel]:
            fail('%s carrier sha %s != expected.json %s' % (rel, got, expected[rel]))
        if got != t['new']:
            fail('%s carrier sha %s != TARGETS new %s' % (rel, got, t['new']))
        if expected[rel] != t['new']:
            fail('%s expected.json %s != TARGETS new %s' % (rel, expected[rel], t['new']))
        try:
            compile(b, rel, 'exec')
        except SyntaxError as e:
            fail('%s carrier does not compile: %s' % (rel, e))
        new_bytes[rel] = b
        out['notes'].append({'target': rel, 'new_sha': got, 'bytes': len(b), 'compiles': True})

    # ---- pre-check 4: current stage-b-code files match the old binding ----
    for rel, t in sorted(TARGETS.items()):
        dst = CAP / rel
        ok, why = code_custody_ok(dst)
        if not ok:
            fail('stage-b-code %s custody: %s' % (rel, why))
        got = sha_file(dst)
        if got != t['old']:
            fail('stage-b-code %s sha %s != expected old binding %s' % (rel, got, t['old']))

    # ---- pre-check 5: manifest identity (public_read rules) ----
    ok, why = plain_file_ok(MANIFEST)
    if not ok:
        fail('manifest: %s' % why)
    manifest_raw = MANIFEST.read_bytes()
    if not (1 <= len(manifest_raw) <= (256 << 10)):
        fail('manifest size out of public_read range: %d' % len(manifest_raw))
    try:
        manifest = json.loads(manifest_raw.decode(), object_pairs_hook=pairs_hook)
    except Exception as e:
        fail('manifest parse: %s: %s' % (type(e).__name__, e))
    if not isinstance(manifest, dict) or len(manifest) != 87:
        fail('manifest entry count %s != 87'
             % (len(manifest) if isinstance(manifest, dict) else type(manifest).__name__))
    for k, v in sorted(manifest.items()):
        if not SHA_RE.match(str(v)):
            fail('manifest value not sha256 hex: %s' % k)
    canon_old = sha_bytes(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode())
    if canon_old != OLD_BIND:
        fail('manifest canonical %s != old BIND %s' % (canon_old, OLD_BIND))
    for rel, t in sorted(TARGETS.items()):
        if manifest.get(rel) != t['old']:
            fail('manifest entry %s = %s != old %s' % (rel, manifest.get(rel), t['old']))
    out['notes'].append({'manifest_entries': len(manifest),
                         'manifest_raw_sha': sha_bytes(manifest_raw),
                         'manifest_canonical_matches_old_bind': True})

    # ---- pre-check 6: archive collisions ----
    archives = {}
    for rel, t in sorted(TARGETS.items()):
        arch = CAP / (rel + '.superseded-' + t['old'])
        if arch.exists():
            if sha_file(arch) != t['old']:
                fail('archive collision %s exists with different content' % arch)
            out['notes'].append({'archive_exists': str(arch), 'idempotent': True})
        archives[rel] = arch
    manifest_raw_sha = sha_bytes(manifest_raw)
    manifest_arch = CAP / ('capture-manifest.json.superseded-' + manifest_raw_sha)
    if manifest_arch.exists() and sha_file(manifest_arch) != manifest_raw_sha:
        fail('manifest archive collision %s' % manifest_arch)

    # ---- lock (the same lock the runner takes; fail fast if held) ----
    if not LOCK.exists():
        fail('operation lock file absent: %s' % LOCK)
    try:
        ls = LOCK.lstat()
        if not stat.S_ISREG(ls.st_mode) or ls.st_uid != 0 or (ls.st_mode & 0o077) or ls.st_nlink != 1:
            fail('operation lock custody invalid: uid=%d mode=%s nlink=%d'
                 % (ls.st_uid, oct(stat.S_IMODE(ls.st_mode)), ls.st_nlink))
    except FileNotFoundError:
        fail('operation lock vanished')
    lock_fd = os.open(LOCK, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(lock_fd)
        fail('operation_already_running (lock held by another operation)')

    out['phase'] = 'mutating'
    try:
        # ---- mutate 1: archive current files (idempotent) ----
        for rel, t in sorted(TARGETS.items()):
            arch = archives[rel]
            if not arch.exists():
                data = (CAP / rel).read_bytes()
                if sha_bytes(data) != t['old']:
                    fail('archive readback mismatch for %s' % rel)
                fd = os.open(arch, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, 'wb', closefd=False) as s:
                    s.write(data)
                    s.flush()
                    os.fsync(fd)
                out['notes'].append({'archived': str(arch), 'sha': t['old']})
        if not manifest_arch.exists():
            fd = os.open(manifest_arch, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb', closefd=False) as s:
                s.write(manifest_raw)
                s.flush()
                os.fsync(fd)
            out['notes'].append({'archived': str(manifest_arch), 'sha': manifest_raw_sha})

        # ---- mutate 2: in-place content writes (preserve inode/custody) ----
        for rel in sorted(TARGETS):
            dst = CAP / rel
            with open(dst, 'r+b') as f:
                f.seek(0)
                f.truncate()
                f.write(new_bytes[rel])
                f.flush()
                os.fsync(f.fileno())
            got = sha_file(dst)
            if got != TARGETS[rel]['new']:
                fail('post-write sha mismatch %s: %s' % (rel, got))

        # ---- mutate 3: manifest canonical rewrite with the 13 new entries ----
        new_manifest = dict(manifest)
        for rel, t in sorted(TARGETS.items()):
            new_manifest[rel] = t['new']
        new_raw = json.dumps(new_manifest, sort_keys=True, separators=(',', ':')).encode()
        with open(MANIFEST, 'r+b') as f:
            f.seek(0)
            f.truncate()
            f.write(new_raw)
            f.flush()
            os.fsync(f.fileno())
        back = json.loads(MANIFEST.read_bytes().decode(), object_pairs_hook=pairs_hook)
        if back != new_manifest:
            fail('manifest readback mismatch after rewrite')

        # ---- fsync parent directories ----
        for d in (CAP, CODE_PKG, KNOWN_PKG):
            dfd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
    except SystemExit:
        raise
    except Exception as e:
        fail('mutation exception (phase=mutating): %s: %s' % (type(e).__name__, e))

    out['phase'] = 'post'
    new_bind = sha_bytes(json.dumps(new_manifest, sort_keys=True, separators=(',', ':')).encode())
    out['old_bind_capture'] = OLD_BIND
    out['new_bind_capture'] = new_bind
    out['changed'] = sorted(TARGETS.keys())

    # ---- post-verify A: inline custody + sha over all 87 entries ----
    bad = []
    for rel, wanted in sorted(new_manifest.items()):
        p = CAP / rel
        ok, why = code_custody_ok(p)
        if not ok:
            bad.append({'entry': rel, 'why': why})
            continue
        if sha_file(p) != wanted:
            bad.append({'entry': rel, 'why': 'sha mismatch'})
    if bad:
        fail('post-verify inline custody/sha failures: %s' % json.dumps(bad))
    for rel, t in sorted(TARGETS.items()):
        arch = archives[rel]
        if not arch.is_file() or sha_file(arch) != t['old']:
            fail('archive %s missing or wrong sha post-refresh' % arch)
    if not manifest_arch.is_file() or sha_file(manifest_arch) != manifest_raw_sha:
        fail('manifest archive missing or wrong sha post-refresh')

    # ---- post-verify B: real root_cli.code_binding ----
    try:
        sys.path[:0] = [str(CAP / 'nats-rollout-preservation'), str(CAP / 'nats-known-baseline')]
        import root_cli
        binding = root_cli.code_binding(CAP)
        got_bind = hashlib.sha256(json.dumps(binding, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if got_bind != new_bind:
            fail('code_binding canonical %s != expected new pin %s' % (got_bind, new_bind))
        for rel, t in sorted(TARGETS.items()):
            if binding.get(rel) != t['new']:
                fail('code_binding entry %s wrong: %s' % (rel, binding.get(rel)))
        out['notes'].append({'code_binding_ok': True})
    except SystemExit:
        raise
    except Exception as e:
        fail('code_binding verification: %s: %s' % (type(e).__name__, e))

    emit()
except SystemExit:
    raise
except Exception as e:
    fail('unexpected exception: %s: %s' % (type(e).__name__, e))
