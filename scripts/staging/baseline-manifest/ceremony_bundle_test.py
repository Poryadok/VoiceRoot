"""M11 full-tree ceremony bundle builder test matrix.

The builder (``ceremony_bundle.py``) ships the COMPLETE current-repo runtime
tree through ``--upgrade-idle-baseline-manifest-v1``; its reviewed inventory
is ``baseline_manifest_successor_fixture.json`` (member -> sha256). These
tests drive the builder against a small synthetic source tree + synthetic
fixture + synthetic ELF node binaries, so they need no repo binaries and no
network. The cross-checks that pin the REAL fixture against the repo tree and
the installer constants live in
``nats-rollout-preservation/baseline_manifest_route_test.py``.

Precedent followed: ``nats-rollout-preservation/bundle.py`` (owner-supplied
ELF binaries, symlink-source refusal, sorted capture manifest, USTAR tar,
sorted members, mode 0o400, launcher instantiation, printed bundle sha).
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


# Synthetic member inventory: a few repo-backed files spanning the subtree
# prefixes + a data file, plus the three owner-supplied node binaries.
SYNTH_FILE_BYTES = {
    'nats-rollout-preservation/bridge.py': b'bridge-source-bytes',
    'baseline-manifest/archive.py': b'archive-source-bytes',
    'configure-kubectl-ci.sh': b'configure-kubectl-bytes',
    'nats-known-baseline/deployed-contract.json': b'{"contract":true}',
}
SYNTH_BINARY_BYTES = {
    'nats-known-baseline/kernel': b'\x7fELF' + b'kernel-bytes',
    'nats-rollout-preservation/bootstrap-renewer': b'\x7fELF' + b'renewer-bytes',
    'nats-rollout-preservation/story-current4-probe': b'\x7fELF' + b'probe-bytes',
}
SYNTH_TEMPLATE = (
    "#!/usr/bin/env bash\n"
    "EXPECTED_SHA='__CEREMONY_BUNDLE_SHA256__'\n"
    "EXPECTED_BYTES=__CEREMONY_BUNDLE_BYTES__\n"
    "FILES=__CEREMONY_BUNDLE_FILES__\n"
    "SOURCE=pathlib.Path('__CEREMONY_BUNDLE_PATH__')\n"
)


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
        self.source = self.root / 'source'
        self.source.mkdir()
        # Repo-backed members.
        for name, data in SYNTH_FILE_BYTES.items():
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        # Launcher template (synthetic; the real one is repo-coupled).
        template = self.source / ceremony_bundle.TEMPLATE_RELPATH
        template.parent.mkdir(parents=True, exist_ok=True)
        template.write_text(SYNTH_TEMPLATE)
        # Owner-supplied node binaries.
        self.binaries = {}
        bindir = self.root / 'bin'
        bindir.mkdir()
        for name, data in SYNTH_BINARY_BYTES.items():
            path = bindir / Path(name).name
            path.write_bytes(data)
            self.binaries[name] = path
        # Reviewed fixture over the full synthetic inventory.
        binding = {name: _sha256_hex(data)
                   for name, data in {**SYNTH_FILE_BYTES,
                                      **SYNTH_BINARY_BYTES}.items()}
        self.fixture = self.source / ceremony_bundle.FIXTURE_RELPATH
        self.fixture.parent.mkdir(parents=True, exist_ok=True)
        self.fixture.write_text(json.dumps(binding, indent=2, sort_keys=True))

    def _build(self, out_name='out', **overrides):
        output = self.root / out_name
        kwargs = {'source': self.source, 'fixture': self.fixture}
        kwargs.update(overrides)
        out = io.StringIO()
        with redirect_stdout(out):
            result = ceremony_bundle.build(
                self.binaries['nats-known-baseline/kernel'], output,
                self.binaries['nats-rollout-preservation/bootstrap-renewer'],
                self.binaries['nats-rollout-preservation/story-current4-probe'],
                **kwargs)
        return result, output, out.getvalue()

    def _fixture_binding(self):
        return json.loads(self.fixture.read_bytes())


class TestInventory(_BundleTestCase):

    def test_binary_member_names_are_the_three_node_artifacts(self):
        # Drift guard: the owner-supplied binary slots are exactly the three
        # node artifacts the installer pins (BINARY_PINS / fixture).
        self.assertEqual(set(ceremony_bundle.BINARY_MEMBERS),
                         set(SYNTH_BINARY_BYTES))


class TestBuild(_BundleTestCase):

    def test_build_membership_exact(self):
        binding = self._fixture_binding()
        _, output, _ = self._build()
        with tarfile.open(output / ceremony_bundle.BUNDLE_NAME) as archive:
            names = set(archive.getnames())
        self.assertEqual(names, set(binding) | {'capture-manifest.json'})

    def test_capture_manifest_matches_source_bytes(self):
        _, output, _ = self._build()
        with tarfile.open(output / ceremony_bundle.BUNDLE_NAME) as archive:
            raw = archive.extractfile('capture-manifest.json').read()
        manifest = json.loads(raw)
        # Sorted compact JSON (bundle.py:63 parity).
        self.assertEqual(
            json.dumps(manifest, sort_keys=True,
                       separators=(',', ':')).encode(), raw)
        expected = {name: _sha256_hex(data)
                    for name, data in {**SYNTH_FILE_BYTES,
                                       **SYNTH_BINARY_BYTES}.items()}
        self.assertEqual(manifest, expected)

    def test_build_deterministic(self):
        result_a, output_a, _ = self._build('a')
        result_b, output_b, _ = self._build('b')
        self.assertEqual(
            (output_a / ceremony_bundle.BUNDLE_NAME).read_bytes(),
            (output_b / ceremony_bundle.BUNDLE_NAME).read_bytes())
        self.assertEqual(
            (output_a / ceremony_bundle.LAUNCHER_NAME).read_bytes(),
            (output_b / ceremony_bundle.LAUNCHER_NAME).read_bytes())
        self.assertEqual(result_a, result_b)

    def test_tar_hygiene(self):
        _, output, _ = self._build()
        tar_path = output / ceremony_bundle.BUNDLE_NAME
        # USTAR pinned via the header magic (CPython tarfile does not detect
        # the format on read); POSIX_MAGIC b'ustar\x0000' distinguishes USTAR
        # from GNU b'ustar  \x00'. PAX-ness is pinned by pax_headers below.
        self.assertEqual(tar_path.read_bytes()[257:265], tarfile.POSIX_MAGIC)
        with tarfile.open(tar_path) as archive:
            members = archive.getmembers()
            self.assertEqual([m.name for m in members],
                             sorted(m.name for m in members))
            for member in members:
                self.assertEqual(member.mode, 0o400)
                self.assertEqual(member.pax_headers, {},
                                 'no PAX extension headers')

    def test_printed_and_returned_shas(self):
        result, output, printed = self._build()
        tar_bytes = (output / ceremony_bundle.BUNDLE_NAME).read_bytes()
        self.assertIn(
            f'CEREMONY_BUNDLE_SHA256={result["bundle_sha256"]}', printed)
        self.assertIn('CEREMONY_CAPTURE_MANIFEST_SHA256='
                      f'{result["capture_manifest_sha256"]}', printed)
        self.assertEqual(result['bundle_sha256'], _sha256_hex(tar_bytes))
        with tarfile.open(output / ceremony_bundle.BUNDLE_NAME) as archive:
            manifest_bytes = archive.extractfile('capture-manifest.json').read()
        self.assertEqual(result['capture_manifest_sha256'],
                         _sha256_hex(manifest_bytes))

    def test_launcher_instantiation(self):
        result, output, _ = self._build()
        binding = self._fixture_binding()
        launcher = (output / ceremony_bundle.LAUNCHER_NAME).read_text()
        self.assertNotIn('__CEREMONY_BUNDLE_SHA256__', launcher)
        self.assertNotIn('__CEREMONY_BUNDLE_FILES__', launcher)
        self.assertIn(result['bundle_sha256'], launcher)
        self.assertIn(repr(sorted(set(binding) | {'capture-manifest.json'})),
                      launcher)
        # The node-side bundle path is filled by the owner, not the builder.
        self.assertIn('__CEREMONY_BUNDLE_PATH__', launcher)
        tar_bytes = (output / ceremony_bundle.BUNDLE_NAME).read_bytes()
        self.assertIn(f'EXPECTED_BYTES={len(tar_bytes)}', launcher)


class TestBuildRefusals(_BundleTestCase):

    def _assert_no_output(self, out_name='out'):
        self.assertFalse((self.root / out_name).exists(),
                         'a refused build writes no output')

    def test_missing_source_file_refused(self):
        (self.source / 'nats-rollout-preservation/bridge.py').unlink()
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build()
        self.assertEqual(ctx.exception.reason, 'bundle_source_missing')
        self._assert_no_output()

    def test_member_drift_refused(self):
        # A repo file whose bytes no longer match the reviewed fixture pin.
        (self.source / 'baseline-manifest/archive.py').write_bytes(b'drifted')
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build()
        self.assertEqual(ctx.exception.reason, 'bundle_member_drift')
        self._assert_no_output()

    @unittest.skipUnless(_can_symlink(), 'symlinks unavailable on platform')
    def test_symlink_source_refused(self):
        target = self.source / 'real-bridge.py'
        (self.source / 'nats-rollout-preservation/bridge.py').unlink()
        target.write_bytes(b'y')
        os.symlink(target, self.source / 'nats-rollout-preservation/bridge.py')
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build()
        self.assertEqual(ctx.exception.reason, 'bundle_source_symlink')
        self._assert_no_output()

    def test_fixture_missing_refused(self):
        self.fixture.unlink()
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build()
        self.assertEqual(ctx.exception.reason, 'bundle_fixture_missing')
        self._assert_no_output()

    def test_fixture_invalid_refused(self):
        self.fixture.write_text('{not json')
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build()
        self.assertEqual(ctx.exception.reason, 'bundle_fixture_invalid')
        self._assert_no_output()

    def test_binary_missing_refused(self):
        self.binaries['nats-known-baseline/kernel'].unlink()
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build()
        self.assertEqual(ctx.exception.reason, 'bundle_binary_missing')
        self._assert_no_output()

    def test_binary_not_elf_refused(self):
        self.binaries['nats-rollout-preservation/bootstrap-renewer'] \
            .write_bytes(b'not-an-elf')
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build()
        self.assertEqual(ctx.exception.reason, 'bundle_binary_not_elf')
        self._assert_no_output()

    def test_binary_drift_refused(self):
        # Owner supplies the right magic but the wrong (unpinned) bytes.
        self.binaries['nats-rollout-preservation/story-current4-probe'] \
            .write_bytes(b'\x7fELF' + b'wrong-bytes')
        with self.assertRaises(ceremony_bundle.BundleError) as ctx:
            self._build()
        self.assertEqual(ctx.exception.reason, 'bundle_member_drift')
        self._assert_no_output()


if __name__ == '__main__':
    unittest.main()
