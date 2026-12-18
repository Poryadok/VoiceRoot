"""M11 / P2 RED test matrix for the ceremony bundle builder.

Plan: ``.agent/execplans/PLAN_m11_p2_ceremony_runner_20261218.md`` (test
matrix, ``ceremony_bundle_test.py`` rows). RED-first (TDD): the production
module ``ceremony_bundle.py`` does not exist yet, so this file fails at
import with ModuleNotFoundError until the GREEN commit lands.

Precedent followed: ``nats-rollout-preservation/bundle.py`` (explicit file
tuple, symlink-source refusal, sorted compact capture manifest, USTAR tar,
sorted members, mode 0o400, printed bundle sha256).
"""
import hashlib
import io
import json
import os
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import ceremony_bundle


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


class _BundleTestCase(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _make_source(self):
        """A temp package source carrying every RUNTIME_FILE."""
        source = self.root / 'source'
        source.mkdir()
        for name in ceremony_bundle.RUNTIME_FILES:
            (source / name).write_bytes(b'x-' + name.encode())
        return source

    def _build(self, source, out_name='out'):
        output = self.root / out_name
        out = io.StringIO()
        with redirect_stdout(out):
            result = ceremony_bundle.build(output, source)
        return result, output, out.getvalue()


class TestInventory(_BundleTestCase):

    def test_runtime_files_match_package_runtime_modules(self):
        # Drift guard (plan test row 9): RUNTIME_FILES must equal the
        # package's runtime module set — every non-test .py except the
        # builder itself, plus the frozen-records data file. A new runtime
        # module missing from RUNTIME_FILES fails here.
        pkg = Path(ceremony_bundle.__file__).resolve().parent
        runtime = {p.name for p in pkg.glob('*.py')
                   if not p.name.endswith('_test.py')
                   and p.name != 'ceremony_bundle.py'}
        runtime.add('frozen-records.json')
        self.assertEqual(set(ceremony_bundle.RUNTIME_FILES), runtime)

    def test_runtime_files_have_no_duplicates(self):
        self.assertEqual(len(set(ceremony_bundle.RUNTIME_FILES)),
                         len(ceremony_bundle.RUNTIME_FILES))


class TestBuild(_BundleTestCase):

    def test_build_membership_exact(self):
        source = self._make_source()
        _, output, _ = self._build(source)
        with tarfile.open(output / 'ceremony-bundle.tar') as archive:
            names = set(archive.getnames())
        self.assertEqual(names,
                         set(ceremony_bundle.RUNTIME_FILES)
                         | {'capture-manifest.json'})

    def test_capture_manifest_matches_source_bytes(self):
        source = self._make_source()
        _, output, _ = self._build(source)
        with tarfile.open(output / 'ceremony-bundle.tar') as archive:
            raw = archive.extractfile('capture-manifest.json').read()
        manifest = json.loads(raw)
        # Sorted compact JSON (bundle.py:63 parity).
        self.assertEqual(
            json.dumps(manifest, sort_keys=True,
                       separators=(',', ':')).encode(), raw)
        for name in ceremony_bundle.RUNTIME_FILES:
            self.assertEqual(
                manifest[name],
                _sha256_hex((source / name).read_bytes()))

    def test_build_deterministic(self):
        source = self._make_source()
        result_a, output_a, _ = self._build(source, 'a')
        result_b, output_b, _ = self._build(source, 'b')
        self.assertEqual(
            (output_a / 'ceremony-bundle.tar').read_bytes(),
            (output_b / 'ceremony-bundle.tar').read_bytes())
        self.assertEqual(result_a, result_b)

    def test_tar_hygiene(self):
        source = self._make_source()
        _, output, _ = self._build(source)
        tar_path = output / 'ceremony-bundle.tar'
        # USTAR pinned via the header magic: CPython's tarfile does NOT
        # detect the format on read (TarFile.format stays DEFAULT_FORMAT
        # for any archive opened with mode='r'), so the on-disk magic is
        # the honest check. POSIX_MAGIC b'ustar\x0000' distinguishes
        # USTAR from GNU b'ustar  \x00'; PAX-ness is pinned by the
        # pax_headers assertion below (PAX writes the same magic for
        # clean members, so magic alone cannot exclude it).
        self.assertEqual(tar_path.read_bytes()[257:265],
                         tarfile.POSIX_MAGIC)
        with tarfile.open(tar_path) as archive:
            members = archive.getmembers()
            self.assertEqual([m.name for m in members],
                             sorted(m.name for m in members))
            for member in members:
                self.assertEqual(member.mode, 0o400)
                self.assertEqual(member.pax_headers, {},
                                 'no PAX extension headers')

    def test_printed_and_returned_shas(self):
        source = self._make_source()
        result, output, printed = self._build(source)
        tar_bytes = (output / 'ceremony-bundle.tar').read_bytes()
        self.assertIn(
            f'CEREMONY_BUNDLE_SHA256={result["bundle_sha256"]}', printed)
        self.assertIn('CEREMONY_CAPTURE_MANIFEST_SHA256='
                      f'{result["capture_manifest_sha256"]}', printed)
        self.assertEqual(result['bundle_sha256'],
                         _sha256_hex(tar_bytes))
        with tarfile.open(output / 'ceremony-bundle.tar') as archive:
            manifest_bytes = archive.extractfile('capture-manifest.json').read()
        self.assertEqual(result['capture_manifest_sha256'],
                         _sha256_hex(manifest_bytes))


class TestBuildRefusals(_BundleTestCase):

    def test_missing_source_file_refused(self):
        source = self._make_source()
        (source / 'drift.py').unlink()
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build(source)
        self.assertEqual(ctx.exception.reason, 'bundle_source_missing')
        self.assertFalse((self.root / 'out').exists(),
                         'a refused build writes no output')

    @unittest.skipUnless(_can_symlink(), 'symlinks unavailable on platform')
    def test_symlink_source_refused(self):
        source = self._make_source()
        target = source / 'real-drift.py'
        (source / 'drift.py').unlink()
        target.write_bytes(b'y')
        os.symlink(target, source / 'drift.py')
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build(source)
        self.assertEqual(ctx.exception.reason, 'bundle_source_symlink')
        self.assertFalse((self.root / 'out').exists(),
                         'a refused build writes no output')