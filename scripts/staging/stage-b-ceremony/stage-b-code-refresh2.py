#!/usr/bin/env python3
"""Guarded single-file stage-b-code refresh for the T (c8e0c8c8) Stage-B binding.

Replaces EXACTLY one bound file (nats-rollout-preservation/source_plan.py) plus
its capture-manifest.json entry with the verified T bytes supplied by the
transfer carrier. nonnats_plan.py is already at 4ad55bcd (unchanged since the
bf3adedf refresh) and is NOT touched.

The single change is PR #1259 (merge c8e0c8c8): source_plan.py tolerates the
API-added `defaultMode: 420` on publisher ConfigMap volumes under
dry-run=server. Old node bytes 07e097aa (54486) -> new carrier bytes
c8cda369 (55608). The carrier is sha-verified against the expected new digest
before any mutation, so a wrong/corrupt carrier aborts the refresh.

Method (identical machinery to the vetted two-file refresh): archive-then-
replace with IN-PLACE content writes (inode/uid/gid/mode/nlink preserved),
full custody pre-checks, operation_lock mutual exclusion, and post-verification
with both an inline custody walk and the real root_cli.code_binding. Zero
cluster access. Refuses on any mismatch. The real binding is read back and
printed as new_bind_capture for the prepare/apply --binding argument.
"""
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

ROOT = Path('/var/lib/voice-nats-preservation')
CAP = ROOT / 'stage-b-code'
CODE_PKG = CAP / 'nats-rollout-preservation'
MANIFEST = CAP / 'capture-manifest.json'
LOCK = ROOT / 'known-baseline.lock'
# Transfer carrier: exact T blob bytes, scp'd here (pmd-writable), read by root.
CARRIER = Path('/tmp/refresh-carrier-source_plan.py')

# Binding canonical of the CURRENT (pre-refresh2) manifest: source_plan
# 07e097aa + nonnats 4ad55bcd over 87 entries. Gate: refuse unless it matches.
OLD_BIND = 'b2f68ca5a33502305ed156248a6cebae9c92d1d89dc9ee188905b760dd14e4a2'
SHA_RE = re.compile(r'^[a-f0-9]{64}$')

TARGETS = {
    'nats-rollout-preservation/source_plan.py': {
        'old': '07e097aa47f69be6a1a0ffb36a3914f4bfb19511abe4aa9223dc781c33c54e61',
        'new': 'c8cda3695e04d60d07f4a05e327ad96ac7df28d600e68ead79aae7ac146c3020',
    },
}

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


def emit():
    verdict = 'REFRESH_DONE' if not out['errors'] else 'REFRESH_FAIL'
    out['verdict'] = verdict
    print('===REFRESH_BEGIN===')
    print(json.dumps(out, sort_keys=True, indent=1, default=str))
    print('===REFRESH_END===')
    sys.exit(0 if verdict == 'REFRESH_DONE' else 2)


def fail(msg):
    out['errors'].append(msg)
    emit()


try:
    # ---- environment gates ----
    if os.geteuid() != 0 or sys.platform != 'linux':
        fail('must run as root on linux (euid=%d platform=%s)' % (os.geteuid(), sys.platform))

    # ---- pre-check 1: carrier carries the expected new source_plan bytes ----
    new_bytes = {}
    carrier_ok, carrier_why = plain_file_ok(CARRIER)
    if not carrier_ok:
        fail('carrier %s: %s' % (CARRIER, carrier_why))
    carrier_b = CARRIER.read_bytes()
    carrier_sha = sha_bytes(carrier_b)
    for rel, t in sorted(TARGETS.items()):
        name = rel.split('/', 1)[1]
        if carrier_sha != t['new']:
            fail('carrier sha %s != expected new %s' % (carrier_sha, t['new']))
        try:
            compile(carrier_b, name, 'exec')
        except SyntaxError as e:
            fail('carrier does not compile: %s' % e)
        new_bytes[rel] = carrier_b
        out['notes'].append({'carrier': str(CARRIER), 'name': name,
                             'sha': carrier_sha, 'bytes': len(carrier_b)})

    # ---- pre-check 2: current stage-b-code files match the old binding ----
    for rel, t in sorted(TARGETS.items()):
        dst = CAP / rel
        ok, why = code_custody_ok(dst)
        if not ok:
            fail('stage-b-code %s custody: %s' % (rel, why))
        got = sha_file(dst)
        if got != t['old']:
            fail('stage-b-code %s sha %s != expected old binding %s' % (rel, got, t['old']))

    # ---- pre-check 3: manifest identity (public_read rules: regular, no
    # symlink, 1..256KiB, stable; parse with duplicate-key rejection) ----
    ok, why = plain_file_ok(MANIFEST)
    if not ok:
        fail('manifest: %s' % why)
    manifest_raw = MANIFEST.read_bytes()
    if not (1 <= len(manifest_raw) <= (256 << 10)):
        fail('manifest size out of public_read range: %d' % len(manifest_raw))

    def pairs_hook(rows):
        value = {}
        for key, item in rows:
            if key in value:
                raise ValueError('duplicate manifest key: %s' % key)
            value[key] = item
        return value

    try:
        manifest = json.loads(manifest_raw.decode(), object_pairs_hook=pairs_hook)
    except Exception as e:
        fail('manifest parse: %s: %s' % (type(e).__name__, e))
    if not isinstance(manifest, dict) or len(manifest) != 87:
        fail('manifest entry count %s != 87' % (len(manifest) if isinstance(manifest, dict) else type(manifest).__name__))
    for k, v in sorted(manifest.items()):
        if not SHA_RE.match(str(v)):
            fail('manifest value not sha256 hex: %s' % k)
    canon_old = sha_bytes(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode())
    if canon_old != OLD_BIND:
        fail('manifest canonical %s != old BIND_CAPTURE %s' % (canon_old, OLD_BIND))
    for rel, t in sorted(TARGETS.items()):
        if manifest.get(rel) != t['old']:
            fail('manifest entry %s = %s != old %s' % (rel, manifest.get(rel), t['old']))
    out['notes'].append({'manifest_entries': len(manifest), 'manifest_raw_sha': sha_bytes(manifest_raw),
                         'manifest_canonical_matches_old_bind': True})

    # ---- pre-check 4: archive collisions ----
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

        # ---- mutate 3: manifest canonical rewrite with the new entry ----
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
        for d in (CAP, CODE_PKG):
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