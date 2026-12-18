"""M11 / P2 ceremony runner — the node-facing mechanics around the P1 CLI.

Plan: ``.agent/execplans/PLAN_m11_p2_ceremony_runner_20261218.md``. This
module migrates the frozen node runner's mechanics
(``stage-b-ceremony/stage-b-runner.py``, ``nats-known-baseline/root_main.py``,
``nats-rollout-preservation/root_cli.py`` — read, never modified) onto the
re-architected package, wrapping the P1 ceremony CLI
(``ceremony_cli.main``). It is the repo-side half of the M11 bundle route;
the route handler, its receipt, and the marker
``code-baseline-manifest-preserved`` live in the frozen ``installer.py``
and are the P3 owner-gated custody transition — NOT this module.

Invocation::

    python ceremony_runner.py --code DIR --pin SHA256 --phase PHASE \
        --lock-dir DIR -- [P1 flags...]

The FIRST ``--`` splits runner flags from the forwarded P1 remainder
(manual split; the P1 flag surface stays owned by P1 — reviewed in P1,
the runner adds mechanics only). ``--phase`` is runner-owned: validated
against ``drift.PHASES`` and injected into the forwarded argv (a
``--phase`` inside the remainder is a refusal — no double specification).
The forwarded remainder must contain a non-empty ``--out-dir`` (either
``--out-dir X`` or ``--out-dir=X``; last wins — P1 argparse semantics).

Mechanics order (fail-closed; every refusal = exit 2 + one stderr token
``ceremony_runner: mechanics refusal: <token>``, never a verdict, and NO
artifacts; the ``internal_error`` refusal may add a second detail line
carrying the exception CLASS NAME ONLY — never the message):

1. Root/platform gate (frozen parity ``stage-b-runner.py:338``: euid 0
   AND linux — FIRST, before every other check).
2. Separator / phase / out-dir argument checks (mechanics class; argparse
   usage errors keep the standard argparse exit 2 + usage text).
3. Code pin verification: ``--pin`` is the sha256 of the bundle's
   ``capture-manifest.json`` bytes (owner records it from builder output;
   frozen parity ``stage-b-runner.py:340``); manifest-driven per-file
   sha256 + custody, no extras-scan (frozen ``code_binding`` precedent).
4. Operation lock ``<lock-dir>/ceremony-runner.lock`` (frozen parity
   ``root_main.py:48-58``): serializes the check-then-write sequence
   (out-dir emptiness + artifact writes) against concurrent runs. The
   lock guards the artifact directory, not the cluster (P1 does no
   cluster I/O).
5. Out-dir emptiness (frozen fresh-run discipline, parity
   ``stage-b-runner.py:370-371``; P1 itself has NO emptiness check —
   ``os.makedirs(exist_ok=True)``, ``ceremony_cli.py:435`` — so this is
   new discipline, not a duplicate).
6. In-process ``ceremony_cli.main(forwarded + ['--phase', phase])``.
7. Exclusive mechanics receipt ``<out-dir>/runner_mechanics.json``
   (schema ``voice-staging-baseline-runner-mechanics-v1``; written ONLY
   after mechanics pass and P1 returns; O_CREAT|O_EXCL, 0o600).
8. Return the P1 exit code verbatim (never rewritten).

Exit-code discipline (three-way, never conflated — P1 inherited): ``0``
P1 verdict OK, ``1`` P1 verdict HALT (a real result), ``2`` tooling or
mechanics refusal. An unexpected P1 exit code or exception is the
``internal_error`` refusal (the exception CLASS NAME ONLY, never the
message — frozen parity ``root_main.py:45-46``); an out-of-contract exit
code is never forwarded as a verdict.

Injectable seams (module-level names; ``_default_*`` counterparts are the
POSIX defaults; NO top-level ``fcntl``/``os.geteuid`` dependency — the
module imports cleanly on any platform, the suite runs on Windows locally
and Linux in CI/docker; tests patch the seam names)::

    _require_root_platform()             root/platform gate
    _check_code_custody(code_dir, path)  file + parent custody walk
    _lock_open(path) -> fd               lock file open
    _lock_flock(fd)                      non-blocking exclusive flock
    _lock_custody_ok(st) -> bool         lock file custody predicate
    _custody_ok(st) -> bool              pure code-file custody predicate

The P1 call dispatches through the ``ceremony_cli.main`` module attribute
(lazy lookup) so tests can intercept the in-process call.

Boundaries: no cluster I/O anywhere (file-only + flock); the runner does
NOT sign or freeze the baseline (owner Phase 5, P1 boundary inherited);
data-preservation is never waivable and no waiver converts a HALT into a
pass; this module is NOT run on the node by the assistant — the owner
applies the bundle per the approved runbook (P3).
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys

import ceremony_cli
import drift

MECHANICS_RECEIPT_SCHEMA = 'voice-staging-baseline-runner-mechanics-v1'
MECHANICS_RECEIPT_NAME = 'runner_mechanics.json'
LOCK_NAME = 'ceremony-runner.lock'
SHA256_RE = re.compile(r'[0-9a-f]{64}')
VERDICTS = {0: 'OK', 1: 'HALT', 2: 'TOOLING'}


class _Refusal(Exception):
    """A mechanics refusal: exit 2, one stderr token, never a verdict."""

    def __init__(self, token, detail=None):
        super().__init__(token)
        self.token = token
        self.detail = detail


# ---------------------------------------------------------------------------
# Injectable primitives (POSIX defaults; tests patch the seam names)
# ---------------------------------------------------------------------------

def _default_require_root_platform():
    # Frozen parity stage-b-runner.py:338: euid 0 AND linux. A platform
    # without geteuid cannot establish root -> refuse (fail-closed).
    geteuid = getattr(os, 'geteuid', None)
    if geteuid is None or geteuid() != 0 or sys.platform != 'linux':
        raise _Refusal('root_platform_required')


_require_root_platform = _default_require_root_platform


def _custody_ok(st):
    # Pure predicate (frozen root_cli.py:54-56 parity, file scope):
    # S_ISREG, uid 0, no 0o022 bits, nlink 1.
    return (stat.S_ISREG(st.st_mode) and st.st_uid == 0
            and not (st.st_mode & 0o022) and st.st_nlink == 1)


def _default_check_code_custody(code_dir, path):
    # Frozen parity root_cli.py:89-93: the file and each parent up to
    # AND INCLUDING the code dir; lstat everywhere (symlinks are never
    # followed); a walk that never reaches the boundary is a violation.
    target = os.path.abspath(path)
    if not _custody_ok(os.lstat(target)):
        raise _Refusal('code_custody_invalid')
    boundary = os.path.abspath(code_dir)
    current = os.path.dirname(target)
    while True:
        st = os.lstat(current)
        if (not stat.S_ISDIR(st.st_mode) or st.st_uid != 0
                or st.st_mode & 0o022 or stat.S_ISLNK(st.st_mode)):
            raise _Refusal('code_custody_invalid')
        if os.path.abspath(current) == boundary:
            break
        parent = os.path.dirname(current)
        if parent == current:  # filesystem root without the boundary
            raise _Refusal('code_custody_invalid')
        current = parent


_check_code_custody = _default_check_code_custody


def _default_lock_open(path):
    # Frozen parity root_main.py:50 (O_NOFOLLOW/O_NONBLOCK where the
    # platform has them; the node is Linux).
    flags = (os.O_RDWR | os.O_CREAT
             | getattr(os, 'O_NOFOLLOW', 0)
             | getattr(os, 'O_NONBLOCK', 0))
    return os.open(path, flags, 0o600)


_lock_open = _default_lock_open


def _default_lock_flock(fd):
    # Lazy resolve: no top-level fcntl dependency (the module imports
    # cleanly on Windows; the flock path is node/POSIX-only).
    import fcntl
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


_lock_flock = _default_lock_flock


def _default_lock_custody_ok(st):
    # Pure predicate (frozen root_main.py:53 parity): S_ISREG, uid 0,
    # mode & 0o077 == 0, nlink 1.
    return (stat.S_ISREG(st.st_mode) and st.st_uid == 0
            and not (st.st_mode & 0o077) and st.st_nlink == 1)


_lock_custody_ok = _default_lock_custody_ok


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_arg(value):
    # argparse type validator: the --pin FORMAT is the usage-error class,
    # distinct from the mechanics refusal dialect.
    if not SHA256_RE.fullmatch(value):
        raise argparse.ArgumentTypeError(
            'expected a 64-character lowercase sha256 hex digest')
    return value


def _read_file_no_follow(path):
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags)
    try:
        chunks = []
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            chunks.append(chunk)
        return b''.join(chunks)
    finally:
        os.close(fd)


def _sha256_file(path):
    digest = hashlib.sha256()
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    fd = os.open(path, flags)
    try:
        while True:
            chunk = os.read(fd, 1 << 20)
            if not chunk:
                break
            digest.update(chunk)
        return digest.hexdigest()
    finally:
        os.close(fd)


def _split_argv(argv):
    # The FIRST '--' splits runner flags from the forwarded P1 remainder
    # (manual split — a nested parser would let the P1 flag surface leak
    # into the runner's). Values containing '--' after the separator are
    # forwarded verbatim (P1's argparse handles them).
    try:
        index = argv.index('--')
    except ValueError:
        raise _Refusal('separator_missing') from None
    return argv[:index], argv[index + 1:]


def _extract_out_dir(remainder):
    # The forwarded remainder must carry a non-empty --out-dir (either
    # ``--out-dir X`` or ``--out-dir=X``; last wins — P1 argparse
    # semantics). A dangling trailing --out-dir carries no value: the
    # runner cannot determine the artifact destination -> None (refuse,
    # fail-closed).
    out_dir = None
    index = 0
    while index < len(remainder):
        token = remainder[index]
        if token == '--out-dir':
            if index + 1 >= len(remainder):
                return None
            out_dir = remainder[index + 1]
            index += 2
        elif token.startswith('--out-dir='):
            out_dir = token[len('--out-dir='):]
            index += 1
        else:
            index += 1
    return out_dir or None


# ---------------------------------------------------------------------------
# Mechanics steps
# ---------------------------------------------------------------------------

def _manifest_object_pairs(pairs):
    # Duplicate JSON keys are rejected, not silently last-wins
    # (frozen code_binding parity: root_cli.py:77-84 guarded
    # duplicates via object_pairs). The ValueError maps to
    # pin_manifest_invalid in the caller's except-clause.
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate manifest key: ' + repr(key))
        result[key] = value
    return result


def _verify_code_pin(code_dir, pin):
    # Manifest-driven (frozen code_binding precedent: no extras-scan —
    # extra files in the code dir are not refused). The manifest itself
    # is pinned by --pin (sha256 of its bytes); listed files are verified
    # by per-file sha256 + custody. A missing listed file is ``code_
    # missing`` — a deliberate split from the frozen
    # ``rollout_code_custody_invalid``, which conflated missing and
    # custody (plan).
    manifest_path = os.path.join(code_dir, 'capture-manifest.json')
    try:
        st = os.lstat(manifest_path)
    except OSError:
        raise _Refusal('pin_manifest_invalid') from None
    if stat.S_ISLNK(st.st_mode):
        # The manifest itself must not be a symlink (platform-independent
        # refusal; the O_NOFOLLOW read below is the node-side belt).
        raise _Refusal('pin_manifest_invalid')
    try:
        raw = _read_file_no_follow(manifest_path)
    except OSError:
        raise _Refusal('pin_manifest_invalid') from None
    if _sha256_hex(raw) != pin:
        raise _Refusal('pin_mismatch')
    try:
        manifest = json.loads(raw,
                              object_pairs_hook=_manifest_object_pairs)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        # Duplicate keys raise ValueError inside the hook -> same class.
        raise _Refusal('pin_manifest_invalid') from None
    if not isinstance(manifest, dict):
        raise _Refusal('pin_manifest_invalid')
    if not manifest:
        # A manifest that verifies ZERO files cannot establish the pin
        # (frozen code_binding required a non-empty inventory,
        # root_cli.py:77-84). Fail closed.
        raise _Refusal('pin_manifest_invalid')
    for relative, wanted in manifest.items():
        if (not isinstance(relative, str) or not isinstance(wanted, str)
                or not SHA256_RE.fullmatch(wanted)):
            raise _Refusal('pin_manifest_invalid')
        parts = relative.replace('\\', '/').split('/')
        if ('..' in parts or relative.startswith('/')
                or os.path.isabs(relative)):
            raise _Refusal('pin_manifest_invalid')
        path = os.path.join(code_dir, relative)
        try:
            if not os.path.lexists(path):
                raise _Refusal('code_missing')
            _check_code_custody(code_dir, path)
            actual = _sha256_file(path)
        except _Refusal:
            raise
        except OSError:
            # The listed file vanished or became unreadable mid-check.
            raise _Refusal('code_missing') from None
        if actual != wanted:
            raise _Refusal('code_changed')


def _acquire_lock(lock_dir):
    # Frozen parity root_main.py:48-58; runner-namespaced tokens (plan
    # Q4 — the frozen operation_lock_* names belong to the frozen Blocked
    # dialect). Returns (fd, lock_path); the caller closes fd in finally
    # (process death releases the flock).
    if not os.path.isdir(lock_dir):
        raise _Refusal('lock_dir_missing')
    lock_path = os.path.join(lock_dir, LOCK_NAME)
    try:
        fd = _lock_open(lock_path)
    except OSError:
        # A lock file that cannot be opened (permissions/ownership/
        # symlink under O_NOFOLLOW) is a custody-class failure: the
        # runner cannot establish the lock.
        raise _Refusal('lock_custody_invalid') from None
    try:
        if not _lock_custody_ok(os.fstat(fd)):
            raise _Refusal('lock_custody_invalid')
        try:
            _lock_flock(fd)
        except BlockingIOError:
            raise _Refusal('already_running') from None
    except BaseException:
        os.close(fd)
        raise
    return fd, lock_path


def _check_out_dir_empty(out_dir):
    # Fresh-run discipline (frozen parity stage-b-runner.py:370-371):
    # absent -> OK (P1 creates it); present and empty -> OK; present and
    # non-empty -> refuse.
    if not os.path.isdir(out_dir):
        return
    if os.listdir(out_dir):
        raise _Refusal('out_dir_not_empty')


def _write_receipt(out_dir, phase, pin, lock_path, exit_code):
    # P1 artifact format parity (ceremony_cli.py:348-350): sorted-key
    # JSON, indent 2, trailing newline. Exclusive O_CREAT|O_EXCL (+
    # O_NOFOLLOW where available), 0o600; a failed write never leaves a
    # partial receipt behind.
    receipt = {
        'schema': MECHANICS_RECEIPT_SCHEMA,
        'phase': phase,
        'code_pin_sha256': pin,
        'lock': {'path': lock_path, 'acquired': True},
        'exit_code': exit_code,
        'verdict': VERDICTS[exit_code],
    }
    path = os.path.join(out_dir, MECHANICS_RECEIPT_NAME)
    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError:
        raise _Refusal('receipt_write_failed') from None
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, 'O_NOFOLLOW', 0))
    try:
        fd = os.open(path, flags, 0o600)
    except OSError:
        raise _Refusal('receipt_write_failed') from None
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(json.dumps(receipt, sort_keys=True, indent=2)
                         + '\n')
    except OSError:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise _Refusal('receipt_write_failed') from None


def _build_parser():
    parser = argparse.ArgumentParser(
        prog='ceremony_runner.py',
        description='M11 ceremony runner: the frozen node mechanics '
                    'around the P1 ceremony CLI (see module docstring; '
                    'it does not sign or freeze the baseline).')
    parser.add_argument('--code', required=True,
                        help='extracted bundle directory (must contain '
                             'capture-manifest.json)')
    parser.add_argument('--pin', required=True, type=_sha256_arg,
                        help='sha256 of the bundle capture-manifest.json '
                             'bytes (builder output CEREMONY_CAPTURE_'
                             'MANIFEST_SHA256)')
    parser.add_argument('--phase', required=True,
                        help='verification phase: ' + '|'.join(
                            sorted(drift.PHASES)))
    parser.add_argument('--lock-dir', required=True,
                        help='directory holding the operation lock ('
                             + LOCK_NAME + ')')
    return parser


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main(argv=None):
    """CLI entry; returns the exit code (P1's 0/1/2, or 2 on refusal)."""
    argv = list(sys.argv[1:] if argv is None else argv)
    try:
        # 1. Root/platform gate — FIRST, before every other check.
        _require_root_platform()
        # 2. Argument checks (mechanics class; argparse usage errors
        #    keep their own exit-2 class).
        runner_args, remainder = _split_argv(argv)
        args = _build_parser().parse_args(runner_args)
        for token in remainder:
            if token == '--phase' or token.startswith('--phase='):
                raise _Refusal('phase_in_remainder')
        if args.phase not in drift.PHASES:
            raise _Refusal('phase_invalid')
        out_dir = _extract_out_dir(remainder)
        if not out_dir:
            raise _Refusal('out_dir_missing')
        # 3. Code pin verification.
        _verify_code_pin(args.code, args.pin)
        # 4. Operation lock.
        fd, lock_path = _acquire_lock(args.lock_dir)
        try:
            # 5. Out-dir emptiness.
            _check_out_dir_empty(out_dir)
            # 6. In-process P1 invocation (module-attribute dispatch so
            #    tests can intercept; the P1 flag surface is P1-owned).
            try:
                exit_code = ceremony_cli.main(
                    [*remainder, '--phase', args.phase])
            except _Refusal:
                raise
            except BaseException as exc:
                # Fail-closed: the exception CLASS NAME ONLY, never the
                # message (frozen parity root_main.py:45-46).
                raise _Refusal('internal_error',
                               detail=type(exc).__name__) from None
            if type(exit_code) is not int or exit_code not in VERDICTS:
                # An out-of-contract exit code is never a verdict.
                # ``type()`` is strict on purpose: bools compare and
                # hash equal to ints (True == 1 would map to HALT,
                # False to OK) and must never be forwarded.
                raise _Refusal('internal_error')
            # 7. Exclusive mechanics receipt.
            _write_receipt(out_dir, args.phase, args.pin, lock_path,
                           exit_code)
            # 8. Return the P1 exit code verbatim (never rewritten).
            return exit_code
        finally:
            os.close(fd)
    except _Refusal as refusal:
        print(f'ceremony_runner: mechanics refusal: {refusal.token}',
              file=sys.stderr)
        if refusal.detail:
            print(f'ceremony_runner: internal error: {refusal.detail}',
                  file=sys.stderr)
        return 2
    except SystemExit as exc:  # runner argparse usage errors
        return exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:  # fail-closed: no raw traceback, class name
        print('ceremony_runner: mechanics refusal: internal_error',
              file=sys.stderr)
        print(f'ceremony_runner: internal error: {type(exc).__name__}',
              file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())