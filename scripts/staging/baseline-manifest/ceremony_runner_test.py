"""M11 / P2 RED test matrix for the ceremony runner mechanics.

Plan: ``.agent/execplans/PLAN_m11_p2_ceremony_runner_20261218.md``
(test matrix, ``ceremony_runner_test.py`` rows). RED-first (TDD): the
production module ``ceremony_runner.py`` does not exist yet, so this file
fails at import with ModuleNotFoundError until the GREEN commit lands.

API contract this file pins (GREEN implements to this spec):

- ``ceremony_runner.main(argv=None) -> int`` — the CLI entry. Returns the
  P1 exit code on success; mechanics refusals return 2; argparse usage
  errors keep the standard argparse exit 2 (distinct tooling class).
  ``main(None)`` reads ``sys.argv[1:]``.
- Refusal dialect: exit 2, stderr line
  ``ceremony_runner: mechanics refusal: <token>``, NEVER a verdict, and NO
  artifacts written. Fixed token set (plan): ``root_platform_required``,
  ``separator_missing``, ``phase_invalid``, ``phase_in_remainder``,
  ``out_dir_missing``, ``pin_manifest_invalid``, ``pin_mismatch``,
  ``code_custody_invalid``, ``code_missing``, ``code_changed``,
  ``lock_dir_missing``, ``lock_custody_invalid``, ``already_running``,
  ``out_dir_not_empty``, ``receipt_write_failed``, ``internal_error``.
  A P1 exception MUST add a detail line carrying the exception CLASS NAME
  ONLY (frozen parity ``root_main.py:45-46``) — never the message.
- Mechanics receipt ``<out-dir>/runner_mechanics.json``, schema
  ``voice-staging-baseline-runner-mechanics-v1``, fields: ``schema``,
  ``phase``, ``code_pin_sha256``, ``lock`` ({``path``, ``acquired``}),
  ``exit_code`` (int), ``verdict`` (0→OK / 1→HALT / 2→TOOLING). Raw file
  format: ``json.dumps(value, sort_keys=True, indent=2) + '\\n'`` (P1
  artifact parity, ceremony_cli.py:348-350). Written ONLY after mechanics
  pass and P1 returns; exclusive O_CREAT|O_EXCL (+O_NOFOLLOW where
  available), 0o600.
- Mechanics order (fail-closed, plan "Mechanics order"): root/platform
  gate → separator/phase/out-dir arg checks → code pin verification →
  lock acquire → out-dir emptiness → in-process ``ceremony_cli.main`` →
  exclusive receipt write → return the P1 exit code.
- Injectable seams (tests patch these; no top-level fcntl/geteuid
  dependency, lazy resolve so the module imports cleanly on Windows):
  ``_require_root_platform()``, ``_check_code_custody(code_dir, path)``,
  ``_lock_open(path) -> fd``, ``_lock_flock(fd)``, ``_lock_custody_ok(st)
  -> bool``, pure predicate ``_custody_ok(st) -> bool`` (file custody:
  S_ISREG, uid 0, no 0o022 bits, nlink 1); ``_default_*`` counterparts
  for each seam. The P1 call MUST dispatch through the ``ceremony_cli.main``
  module attribute (lazy lookup) so tests can intercept the in-process
  call.
- ``--pin`` format (64 lowercase hex) is validated by the runner's own
  argparse type validator (usage-error class); ``--phase`` membership in
  ``drift.PHASES`` is a mechanics refusal (``phase_invalid``).
- Invocation: ``ceremony_runner.py --code DIR --pin SHA256 --phase PHASE
  --lock-dir DIR -- [P1 flags...]``. The FIRST ``--`` splits runner flags
  from the forwarded remainder; the remainder must contain a non-empty
  ``--out-dir`` (either ``--out-dir X`` or ``--out-dir=X``; last wins).
"""

import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import ceremony_cli
import ceremony_runner
import drift

def _real_flock_available():
    """True only where flock ACTUALLY blocks (behavior probe).

    ``oracle_test``'s import-time shim may replace a missing ``fcntl``
    with a no-op stub in ``sys.modules`` (it does, on Windows), so a
    bare ``import fcntl`` is not evidence of real locking. The probe
    opens the same file twice and requires the second non-blocking
    exclusive lock to raise — the exact capability the lock step
    depends on.
    """
    try:
        import fcntl
    except ImportError:
        return False
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'probe.lock')
            first = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
            second = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)
                try:
                    fcntl.flock(second, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    return True  # the second lock really contended
                return False     # no-op stub (or non-blocking flock)
            finally:
                os.close(first)
                os.close(second)
    except (OSError, AttributeError):
        return False


HAVE_FCNTL = _real_flock_available()

try:
    # Test-body access; only exercised when HAVE_FCNTL is True (the
    # probe above guarantees the resolved module really locks — a
    # no-op ``oracle_test`` shim cannot fake the probe).
    import fcntl  # noqa: F401
except ImportError:
    fcntl = None


REFUSAL_PREFIX = 'ceremony_runner: mechanics refusal: '
MECHANICS_RECEIPT_NAME = 'runner_mechanics.json'
MECHANICS_RECEIPT_SCHEMA = 'voice-staging-baseline-runner-mechanics-v1'
LOCK_NAME = 'ceremony-runner.lock'


def _sha256_hex(data):
    return hashlib.sha256(data).hexdigest()


def _can_symlink():
    """True where os.symlink works (Windows needs developer mode)."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'target'
            target.write_bytes(b'x')
            link = Path(tmp) / 'link'
            os.symlink(target, link)
            return True
    except (OSError, NotImplementedError):
        return False


def _fake_stat(mode, uid=0, nlink=1):
    return types.SimpleNamespace(st_mode=mode, st_uid=uid, st_nlink=nlink)


class _RunnerTestCase(unittest.TestCase):

    #: Sample runtime files for the hand-made code directory.
    RUNTIME_SAMPLE = ('drift.py', 'loader.py', 'capture.py')

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.code_dir, self.pin = self._make_code_dir()
        self.lock_dir = self.root / 'lock'
        self.lock_dir.mkdir()
        self.out_dir = self.root / 'out'
        # P1 call recorder: result (int), raises (exception or None),
        # action (callable run before returning the result).
        self.p1 = types.SimpleNamespace(result=0, raises=None, action=None)
        self.p1_calls = []
        self._lock_fds = []
        self._lock_paths = []
        # Neutralize the platform-specific mechanics for cross-platform
        # tests. Tests needing the defaults restore them explicitly
        # (``patch.object(..., new=ceremony_runner._default_*)``) or call
        # the ``_default_*`` function directly.
        for name, repl in (
                ('_require_root_platform', lambda: None),
                ('_check_code_custody', lambda code_dir, path: None),
                ('_lock_custody_ok', lambda st: True),
                ('_lock_flock', lambda fd: None)):
            patcher = patch.object(ceremony_runner, name, repl)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(ceremony_runner, '_lock_open',
                               self._fake_lock_open)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(ceremony_cli, 'main', self._fake_cli_main)
        patcher.start()
        self.addCleanup(patcher.stop)

    # -- fixtures ----------------------------------------------------------

    def _make_code_dir(self, name='code'):
        code = self.root / name
        code.mkdir()
        manifest = {}
        for fname in self.RUNTIME_SAMPLE:
            data = b'# reviewed runtime file ' + fname.encode()
            (code / fname).write_bytes(data)
            manifest[fname] = _sha256_hex(data)
        manifest_bytes = self._manifest_bytes(manifest)
        (code / 'capture-manifest.json').write_bytes(manifest_bytes)
        return code, _sha256_hex(manifest_bytes)

    def _manifest_bytes(self, entries):
        return json.dumps(entries, sort_keys=True,
                          separators=(',', ':')).encode()

    def _repoint_pin(self, manifest_bytes):
        """Rewrite the code dir manifest; --pin tracks the new bytes."""
        (self.code_dir / 'capture-manifest.json').write_bytes(manifest_bytes)
        self.pin = _sha256_hex(manifest_bytes)

    def _reset_out_dir(self):
        if self.out_dir.exists():
            shutil.rmtree(self.out_dir)

    # -- argv / run helpers --------------------------------------------------

    def _argv(self, code=None, pin=None, phase='ceremony', lock_dir=None,
              separator=True, remainder=None):
        left = ['--code', str(code if code is not None else self.code_dir),
                '--pin', pin if pin is not None else self.pin,
                '--phase', phase,
                '--lock-dir', str(lock_dir if lock_dir is not None
                                 else self.lock_dir)]
        if separator:
            left.append('--')
        right = (remainder if remainder is not None
                 else ['--out-dir', str(self.out_dir)])
        return [*left, *right]

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ceremony_runner.main(argv)
        return code, out.getvalue(), err.getvalue()

    def _assert_refusal(self, result, token, p1_called=False,
                        preexisting=()):
        code, _out, err = result
        self.assertEqual(code, 2, result)
        self.assertTrue(
            err.startswith(REFUSAL_PREFIX + token + '\n'), repr(err))
        if not p1_called:
            self.assertEqual(self.p1_calls, [], 'P1 must not be invoked')
            self._assert_out_dir_untouched(preexisting)

    def _assert_out_dir_untouched(self, preexisting=()):
        # A refusal writes NO artifacts: the out-dir holds exactly what
        # was there before the run (``preexisting``) — never a receipt.
        if self.out_dir.exists():
            names = sorted(p.name for p in self.out_dir.iterdir())
            self.assertNotIn(MECHANICS_RECEIPT_NAME, names,
                             'a refused run writes no receipt')
            self.assertEqual(names, sorted(preexisting),
                             'refusal leaves the out-dir untouched')

    def _read_receipt(self):
        raw = (self.out_dir / MECHANICS_RECEIPT_NAME).read_bytes()
        return raw, json.loads(raw)

    # -- fake seams ----------------------------------------------------------

    def _fake_lock_open(self, path):
        fd = os.open(os.devnull, os.O_RDWR)
        self._lock_fds.append(fd)
        self._lock_paths.append(path)
        return fd

    def _fake_cli_main(self, argv):
        self.p1_calls.append(list(argv))
        if self.p1.raises is not None:
            raise self.p1.raises
        if self.p1.action is not None:
            self.p1.action()
        return self.p1.result


class TestRootGate(_RunnerTestCase):

    def test_default_gate_decision_table(self):
        # Frozen parity stage-b-runner.py:338: euid 0 AND linux, else
        # refusal. os.geteuid is absent on Windows -> create=True.
        cases = [(0, 'linux', True), (1000, 'linux', False),
                 (0, 'darwin', False), (1000, 'darwin', False),
                 (0, 'win32', False)]
        for uid, platform, ok in cases:
            with patch.object(os, 'geteuid', create=True,
                              return_value=uid), \
                    patch.object(sys, 'platform', platform):
                if ok:
                    ceremony_runner._default_require_root_platform()
                else:
                    with self.assertRaises(ceremony_runner._Refusal) as ctx:
                        ceremony_runner._default_require_root_platform()
                    self.assertEqual(ctx.exception.token,
                                     'root_platform_required')

    def test_gate_runs_first(self):
        # Ordering: the gate precedes every other check — even when the
        # separator is missing too, the gate token wins.
        with patch.object(ceremony_runner, '_require_root_platform',
                          side_effect=ceremony_runner._Refusal(
                              'root_platform_required')):
            result = self._run(self._argv(separator=False))
        self._assert_refusal(result, 'root_platform_required')

    def test_gate_wiring_via_seam(self):
        with patch.object(ceremony_runner, '_require_root_platform') as gate:
            result = self._run(self._argv())
        self.assertEqual(result[0], 0, result)
        gate.assert_called_once_with()


class TestArgvSplit(_RunnerTestCase):

    def test_separator_missing(self):
        self._assert_refusal(self._run(self._argv(separator=False)),
                             'separator_missing')

    def test_forwards_remainder_with_injected_phase(self):
        remainder = ['--capture-doc', 'cap.json',
                     '--out-dir', str(self.out_dir),
                     '--source-sha', 'a' * 40]
        self._run(self._argv(remainder=remainder))
        self.assertEqual(self.p1_calls,
                         [[*remainder, '--phase', 'ceremony']])

    def test_phase_injected_for_every_phase(self):
        for phase in sorted(drift.PHASES):
            with self.subTest(phase=phase):
                self._reset_out_dir()
                self.p1_calls.clear()
                result = self._run(self._argv(phase=phase))
                self.assertEqual(result[0], 0, result)
                self.assertEqual(self.p1_calls[-1],
                                 ['--out-dir', str(self.out_dir),
                                  '--phase', phase])
                _raw, receipt = self._read_receipt()
                self.assertEqual(receipt['phase'], phase)

    def test_phase_equals_form_on_runner_side(self):
        argv = ['--code', str(self.code_dir), '--pin', self.pin,
                '--phase=steady', '--lock-dir', str(self.lock_dir),
                '--', '--out-dir', str(self.out_dir)]
        result = self._run(argv)
        self.assertEqual(result[0], 0, result)
        self.assertEqual(self.p1_calls[-1],
                         ['--out-dir', str(self.out_dir),
                          '--phase', 'steady'])

    def test_phase_in_remainder_space_form(self):
        remainder = ['--out-dir', str(self.out_dir), '--phase', 'steady']
        self._assert_refusal(
            self._run(self._argv(remainder=remainder)),
            'phase_in_remainder')

    def test_phase_in_remainder_equals_form(self):
        remainder = ['--out-dir', str(self.out_dir), '--phase=steady']
        self._assert_refusal(
            self._run(self._argv(remainder=remainder)),
            'phase_in_remainder')

    def test_phase_in_remainder_wins_over_out_dir_missing(self):
        # Ordering: phase checks precede the out-dir presence check.
        self._assert_refusal(
            self._run(self._argv(remainder=['--phase', 'steady'])),
            'phase_in_remainder')

    def test_phase_invalid(self):
        self._assert_refusal(self._run(self._argv(phase='bogus')),
                             'phase_invalid')

    def test_out_dir_missing(self):
        self._assert_refusal(
            self._run(self._argv(remainder=['--capture-doc', 'cap.json'])),
            'out_dir_missing')

    def test_out_dir_empty_value(self):
        remainder = ['--out-dir=', '--capture-doc', 'cap.json']
        self._assert_refusal(self._run(self._argv(remainder=remainder)),
                             'out_dir_missing')

    def test_out_dir_dangling(self):
        # A trailing bare --out-dir carries no value: the runner cannot
        # determine the artifact destination -> refuse (fail-closed).
        self._assert_refusal(
            self._run(self._argv(remainder=['--capture-doc', 'cap.json',
                                            '--out-dir'])),
            'out_dir_missing')

    def test_out_dir_last_wins(self):
        other = self.root / 'other-out'
        remainder = ['--out-dir', str(other),
                     '--out-dir', str(self.out_dir)]
        result = self._run(self._argv(remainder=remainder))
        self.assertEqual(result[0], 0, result)
        self.assertTrue((self.out_dir / MECHANICS_RECEIPT_NAME).is_file())
        self.assertFalse(other.exists(), 'first --out-dir must not be used')

    def test_empty_remainder_out_dir_missing(self):
        self._assert_refusal(self._run(self._argv(remainder=[])),
                             'out_dir_missing')

    def test_missing_runner_flag_phase(self):
        argv = ['--code', str(self.code_dir), '--pin', self.pin,
                '--lock-dir', str(self.lock_dir), '--',
                '--out-dir', str(self.out_dir)]
        code, _out, err = self._run(argv)
        self.assertEqual(code, 2)
        self.assertIn('--phase', err)  # argparse usage-error class

    def test_missing_runner_flag_pin(self):
        argv = ['--code', str(self.code_dir), '--phase', 'ceremony',
                '--lock-dir', str(self.lock_dir), '--',
                '--out-dir', str(self.out_dir)]
        code, _out, err = self._run(argv)
        self.assertEqual(code, 2)
        self.assertIn('--pin', err)

    def test_pin_format_validator(self):
        # --pin format (64 lowercase hex) is the argparse usage-error
        # class, distinct from the mechanics refusal dialect.
        for bad in ('XYZ', 'A' * 64, '0' * 63, '0' * 65, ''):
            with self.subTest(bad=bad):
                result = self._run(self._argv(pin=bad))
                self.assertEqual(result[0], 2, result)
                self.assertIn('--pin', result[2])
                self.assertNotIn(REFUSAL_PREFIX, result[2])


class TestCodePin(_RunnerTestCase):

    def test_happy_path_passes_pin_verification(self):
        result = self._run(self._argv())
        self.assertEqual(result[0], 0, result)
        self.assertEqual(len(self.p1_calls), 1)

    def test_pin_mismatch(self):
        self._assert_refusal(self._run(self._argv(pin='f' * 64)),
                             'pin_mismatch')

    def test_code_changed(self):
        (self.code_dir / 'drift.py').write_bytes(b'# tampered')
        self._assert_refusal(self._run(self._argv()), 'code_changed')

    def test_code_missing(self):
        (self.code_dir / 'drift.py').unlink()
        self._assert_refusal(self._run(self._argv()), 'code_missing')

    def test_manifest_missing(self):
        # The pin cannot be established without the manifest: missing
        # capture-manifest.json -> pin_manifest_invalid (no dedicated
        # token; fail-closed).
        (self.code_dir / 'capture-manifest.json').unlink()
        self._assert_refusal(self._run(self._argv()),
                             'pin_manifest_invalid')

    def test_manifest_malformed_json(self):
        self._repoint_pin(b'{not json')
        self._assert_refusal(self._run(self._argv()),
                             'pin_manifest_invalid')

    def test_manifest_non_mapping(self):
        self._repoint_pin(self._manifest_bytes(['drift.py', 'loader.py']))
        self._assert_refusal(self._run(self._argv()),
                             'pin_manifest_invalid')

    def test_manifest_absolute_entry(self):
        self._repoint_pin(self._manifest_bytes({'/etc/passwd': 'a' * 64}))
        self._assert_refusal(self._run(self._argv()),
                             'pin_manifest_invalid')

    def test_manifest_dotdot_entry(self):
        self._repoint_pin(self._manifest_bytes({'../evil.py': 'a' * 64}))
        self._assert_refusal(self._run(self._argv()),
                             'pin_manifest_invalid')

    def test_manifest_bad_sha_entry(self):
        self._repoint_pin(self._manifest_bytes({'drift.py': 'XYZ'}))
        self._assert_refusal(self._run(self._argv()),
                             'pin_manifest_invalid')

    def test_manifest_entries_not_all_strings(self):
        for bad in ({'drift.py': 123},
                    {'drift.py': {'sha': 'a' * 64}},
                    {'drift.py': None}):
            with self.subTest(bad=bad):
                self._repoint_pin(self._manifest_bytes(bad))
                self._assert_refusal(self._run(self._argv()),
                                     'pin_manifest_invalid')

    def test_manifest_empty_refused(self):
        # An empty manifest verifies ZERO files: the pin cannot be
        # established from nothing (frozen code_binding required a
        # non-empty inventory, root_cli.py:77-84). Fail closed.
        self._repoint_pin(self._manifest_bytes({}))
        self._assert_refusal(self._run(self._argv()),
                             'pin_manifest_invalid')

    def test_manifest_duplicate_keys_refused(self):
        # Duplicate JSON keys are a malformed/adversarial manifest:
        # Python's json last-wins silently; the frozen code_binding
        # rejected duplicates (object_pairs hook, root_cli.py:77-84).
        sha = _sha256_hex(b'# reviewed runtime file drift.py')
        raw = ('{"drift.py":"%s","drift.py":"%s"}' % (sha, sha)).encode()
        self._repoint_pin(raw)
        self._assert_refusal(self._run(self._argv()),
                             'pin_manifest_invalid')

    @unittest.skipUnless(_can_symlink(), 'symlinks unavailable on platform')
    def test_manifest_symlink_refused(self):
        # capture-manifest.json itself symlinked -> O_NOFOLLOW read
        # refuses (ELOOP) -> pin_manifest_invalid.
        real = self.root / 'real-manifest.json'
        (self.code_dir / 'capture-manifest.json').rename(real)
        os.symlink(real, self.code_dir / 'capture-manifest.json')
        self._assert_refusal(self._run(self._argv()),
                             'pin_manifest_invalid')

    @unittest.skipUnless(_can_symlink(), 'symlinks unavailable on platform')
    def test_default_custody_refuses_symlinked_file(self):
        # Restore the default custody walk: a symlinked runtime file is
        # a custody violation (lstat -> S_ISLNK, not S_ISREG). Works on
        # any platform where symlinks exist, independent of uid.
        outside = self.root / 'outside-drift.py'
        (self.code_dir / 'drift.py').unlink()
        os.symlink(outside, self.code_dir / 'drift.py')
        with patch.object(ceremony_runner, '_check_code_custody',
                          ceremony_runner._default_check_code_custody):
            result = self._run(self._argv())
        self._assert_refusal(result, 'code_custody_invalid')

    def test_custody_refusal_dialect(self):
        with patch.object(
                ceremony_runner, '_check_code_custody',
                side_effect=ceremony_runner._Refusal('code_custody_invalid')):
            result = self._run(self._argv())
        self._assert_refusal(result, 'code_custody_invalid')

    def test_custody_ok_predicate_table(self):
        # Pure predicate: S_ISREG, uid 0, no 0o022 bits, nlink 1.
        good = stat.S_IFREG | 0o444
        cases = [
            (good, 0, 1, True),
            (stat.S_IFDIR | 0o755, 0, 1, False),   # not a regular file
            (stat.S_IFLNK | 0o777, 0, 1, False),   # symlink
            (good, 1000, 1, False),                # not root-owned
            (stat.S_IFREG | 0o664, 0, 1, False),   # group-writable
            (stat.S_IFREG | 0o447, 0, 1, False),   # other-writable
            (good, 0, 2, False),                   # hardlinked
        ]
        for mode, uid, nlink, expected in cases:
            st = _fake_stat(mode, uid, nlink)
            self.assertEqual(ceremony_runner._custody_ok(st), expected,
                             (mode, uid, nlink))

    def test_no_extras_scan(self):
        # Manifest-driven only (frozen code_binding precedent): an extra
        # file in the code dir is NOT refused.
        (self.code_dir / 'extra-unlisted.py').write_bytes(b'# extra')
        result = self._run(self._argv())
        self.assertEqual(result[0], 0, result)


class TestLock(_RunnerTestCase):

    def test_lock_dir_missing(self):
        self._assert_refusal(
            self._run(self._argv(lock_dir=str(self.root / 'nope'))),
            'lock_dir_missing')

    def test_lock_custody_invalid(self):
        with patch.object(ceremony_runner, '_lock_custody_ok',
                          return_value=False):
            result = self._run(self._argv())
        self._assert_refusal(result, 'lock_custody_invalid')

    def test_lock_open_oserror_maps_to_custody_invalid(self):
        # A lock file that cannot be opened (permissions/ownership) is a
        # custody-class failure: the runner cannot establish the lock.
        with patch.object(ceremony_runner, '_lock_open',
                          side_effect=PermissionError):
            result = self._run(self._argv())
        self._assert_refusal(result, 'lock_custody_invalid')

    def test_already_running_via_flock(self):
        with patch.object(ceremony_runner, '_lock_flock',
                          side_effect=BlockingIOError):
            result = self._run(self._argv())
        self._assert_refusal(result, 'already_running')

    def test_lock_fd_released_after_run(self):
        result = self._run(self._argv())
        self.assertEqual(result[0], 0, result)
        self.assertEqual(len(self._lock_fds), 1)
        with self.assertRaises(OSError):
            os.fstat(self._lock_fds[0])  # closed in finally

    def test_lock_reacquirable_between_runs(self):
        first = self._run(self._argv())
        self.assertEqual(first[0], 0, first)
        self._reset_out_dir()
        second = self._run(self._argv())
        self.assertEqual(second[0], 0, second)
        self.assertEqual(len(self._lock_fds), 2)

    @unittest.skipUnless(HAVE_FCNTL, 'fcntl unavailable (Windows)')
    def test_real_flock_contention_then_release(self):
        # POSIX-only end-to-end: an external flock holder makes the
        # runner's default flock fail; after release the next run
        # acquires the same lock file and succeeds.
        lock_path = self.lock_dir / LOCK_NAME
        holder = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        defaults = (
            patch.object(ceremony_runner, '_lock_open',
                         ceremony_runner._default_lock_open),
            patch.object(ceremony_runner, '_lock_flock',
                         ceremony_runner._default_lock_flock),
            patch.object(ceremony_runner, '_lock_custody_ok',
                         return_value=True),
        )
        try:
            for patcher in defaults:
                patcher.start()
            result = self._run(self._argv())
            self._assert_refusal(result, 'already_running')
        finally:
            for patcher in reversed(defaults):
                patcher.stop()
            fcntl.flock(holder, fcntl.LOCK_UN)
            os.close(holder)
        # After release: the next run (still the default open/flock)
        # acquires the same lock file and succeeds end to end.
        for patcher in defaults:
            patcher.start()
        try:
            result = self._run(self._argv())
            self.assertEqual(result[0], 0, result)
            self.assertTrue(
                (self.out_dir / MECHANICS_RECEIPT_NAME).is_file())
        finally:
            for patcher in reversed(defaults):
                patcher.stop()

    def test_lock_custody_predicate_table(self):
        # Pure predicate: S_ISREG, uid 0, mode & 0o077 == 0, nlink 1
        # (frozen root_main.py:53 parity).
        good = stat.S_IFREG | 0o600
        cases = [
            (good, 0, 1, True),
            (stat.S_IFREG | 0o644, 0, 1, False),    # 0o644 & 0o077 != 0
            (stat.S_IFREG | 0o660, 0, 1, False),    # group bits
            (stat.S_IFREG | 0o600, 1000, 1, False),  # not root-owned
            (stat.S_IFREG | 0o600, 0, 2, False),    # hardlinked
            (stat.S_IFDIR | 0o700, 0, 1, False),    # not a regular file
        ]
        for mode, uid, nlink, expected in cases:
            st = _fake_stat(mode, uid, nlink)
            self.assertEqual(
                ceremony_runner._default_lock_custody_ok(st), expected,
                (mode, uid, nlink))


class TestOutDirEmptiness(_RunnerTestCase):

    def test_out_dir_not_empty_refuses_before_p1(self):
        self.out_dir.mkdir()
        (self.out_dir / 'keep.txt').write_text('x')
        result = self._run(self._argv())
        self._assert_refusal(result, 'out_dir_not_empty',
                             preexisting=('keep.txt',))
        self.assertTrue((self.out_dir / 'keep.txt').is_file(),
                        'existing artifact must stay untouched')
        self.assertFalse(
            (self.out_dir / MECHANICS_RECEIPT_NAME).exists())

    def test_out_dir_empty_ok(self):
        self.out_dir.mkdir()
        result = self._run(self._argv())
        self.assertEqual(result[0], 0, result)
        self.assertEqual(len(self.p1_calls), 1)

    def test_out_dir_absent_ok(self):
        result = self._run(self._argv())
        self.assertEqual(result[0], 0, result)
        self.assertEqual(len(self.p1_calls), 1)


class TestHappyPath(_RunnerTestCase):

    def test_receipt_fields_and_format(self):
        result = self._run(self._argv())
        self.assertEqual(result[0], 0, result)
        raw, receipt = self._read_receipt()
        self.assertEqual(
            raw,
            (json.dumps(receipt, sort_keys=True, indent=2) + '\n').encode())
        self.assertEqual(receipt['schema'], MECHANICS_RECEIPT_SCHEMA)
        self.assertEqual(receipt['phase'], 'ceremony')
        self.assertEqual(receipt['code_pin_sha256'], self.pin)
        self.assertEqual(
            receipt['lock'],
            {'path': os.path.join(str(self.lock_dir), LOCK_NAME),
             'acquired': True})
        self.assertEqual(receipt['exit_code'], 0)
        self.assertEqual(receipt['verdict'], 'OK')
        # The receipt is the only artifact (P1 is faked in tests).
        self.assertEqual([p.name for p in self.out_dir.iterdir()],
                         [MECHANICS_RECEIPT_NAME])

    def test_verdict_map(self):
        for p1_code, verdict in ((0, 'OK'), (1, 'HALT'), (2, 'TOOLING')):
            with self.subTest(p1_code=p1_code):
                self._reset_out_dir()
                self.p1.result = p1_code
                self.p1_calls.clear()
                result = self._run(self._argv())
                self.assertEqual(result[0], p1_code, result)
                _raw, receipt = self._read_receipt()
                self.assertEqual(receipt['verdict'], verdict)
                self.assertEqual(receipt['exit_code'], p1_code)

    def test_receipt_exclusive_write(self):
        def squat():
            self.out_dir.mkdir(parents=True, exist_ok=True)
            (self.out_dir / MECHANICS_RECEIPT_NAME).write_text('squatted')
        self.p1.action = squat
        result = self._run(self._argv())
        self._assert_refusal(result, 'receipt_write_failed', p1_called=True)
        self.assertEqual(
            (self.out_dir / MECHANICS_RECEIPT_NAME).read_text(), 'squatted',
            'O_EXCL must not overwrite the squatted file')

    def test_p1_exception_internal_error_no_message_leak(self):
        self.p1.raises = RuntimeError('sensitive-detail-must-not-leak')
        result = self._run(self._argv())
        self._assert_refusal(result, 'internal_error', p1_called=True)
        self.assertIn('RuntimeError', result[2])
        self.assertNotIn('sensitive-detail-must-not-leak', result[2])
        self.assertFalse(
            (self.out_dir / MECHANICS_RECEIPT_NAME).exists(),
            'a refused run writes no receipt')

    def test_unexpected_exit_code_internal_error(self):
        self.p1.result = 7
        code, _out, err = self._run(self._argv())
        self.assertEqual(code, 2)
        self.assertIn(REFUSAL_PREFIX + 'internal_error', err)
        self.assertFalse(
            (self.out_dir / MECHANICS_RECEIPT_NAME).exists())

    def test_p1_bool_exit_code_internal_error(self):
        # Python bools compare/hash equal to ints (True == 1, False
        # == 0): the out-of-contract guard must reject them BY TYPE,
        # never forward a bool as a verdict (True would map to HALT,
        # False to OK).
        for value in (True, False):
            with self.subTest(value=value):
                self._reset_out_dir()
                self.p1.result = value
                self.p1_calls.clear()
                result = self._run(self._argv())
                self.assertEqual(result[0], 2, result)
                self.assertIn(REFUSAL_PREFIX + 'internal_error', result[2])
                self.assertFalse(
                    (self.out_dir / MECHANICS_RECEIPT_NAME).exists(),
                    'a refused run writes no receipt')


class TestRefusalDialect(_RunnerTestCase):
    """The refusal dialect is stable for every token of the frozen set:
    exit 2, exactly one stderr line, no verdict, no artifacts. Per-token
    triggers are exercised in the dedicated classes above; here the
    FORMAT is pinned for the whole vocabulary (a token rename or a
    dialect change fails the token-set pin)."""

    TOKENS = frozenset({
        'root_platform_required', 'separator_missing', 'phase_invalid',
        'phase_in_remainder', 'out_dir_missing', 'pin_manifest_invalid',
        'pin_mismatch', 'code_custody_invalid', 'code_missing',
        'code_changed', 'lock_dir_missing', 'lock_custody_invalid',
        'already_running', 'out_dir_not_empty', 'receipt_write_failed',
        'internal_error',
    })

    def test_token_set_is_frozen(self):
        self.assertEqual(len(self.TOKENS), 16)

    def test_dialect_shape_for_every_token(self):
        for token in sorted(self.TOKENS):
            with self.subTest(token=token):
                self.p1_calls.clear()
                with patch.object(
                        ceremony_runner, '_require_root_platform',
                        side_effect=ceremony_runner._Refusal(token)):
                    result = self._run(self._argv())
                code, _out, err = result
                self.assertEqual(code, 2)
                self.assertEqual(err, REFUSAL_PREFIX + token + '\n')
                self.assertEqual(self.p1_calls, [])
                self._assert_out_dir_untouched()


class TestMainEntry(_RunnerTestCase):

    def test_main_none_reads_sys_argv(self):
        with patch.object(sys, 'argv',
                          ['ceremony_runner.py', *self._argv()]):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = ceremony_runner.main(None)
        self.assertEqual(code, 0, err.getvalue())
        self.assertEqual(len(self.p1_calls), 1)

    def test_module_imports_without_posix_side_effects(self):
        # The suite itself runs on Windows: a top-level ``import fcntl``
        # or ``os.geteuid()`` call would break importing this test file
        # there. This assertion is the explicit hygiene pin: main is
        # callable and returns an int even for empty argv (which refuses
        # with separator_missing -> 2, no side effects).
        self.assertTrue(callable(ceremony_runner.main))
        err = io.StringIO()
        with redirect_stderr(err):
            code = ceremony_runner.main([])
        self.assertIsInstance(code, int)
        self.assertTrue(
            err.getvalue().startswith(REFUSAL_PREFIX), err.getvalue())


class TestMechanicsOrdering(_RunnerTestCase):

    def test_pin_before_lock(self):
        # Both a bad pin and a missing lock dir: the pin token wins
        # (plan order: pin verification precedes lock acquire).
        self._assert_refusal(
            self._run(self._argv(pin='f' * 64,
                                 lock_dir=str(self.root / 'nope'))),
            'pin_mismatch')

    def test_lock_before_out_dir(self):
        # Both lock contention and a non-empty out-dir: already_running
        # wins (plan order: lock precedes the out-dir emptiness check).
        self.out_dir.mkdir()
        (self.out_dir / 'keep.txt').write_text('x')
        with patch.object(ceremony_runner, '_lock_flock',
                          side_effect=BlockingIOError):
            result = self._run(self._argv())
        self._assert_refusal(result, 'already_running',
                             preexisting=('keep.txt',))


if __name__ == '__main__':
    unittest.main()