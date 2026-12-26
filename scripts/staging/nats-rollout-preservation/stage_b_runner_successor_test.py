"""Tests for the Stage-B runner successor-inventory follow-up.

Card ``OPS-STG-STAGE-B-RUNNER-INVENTORY-V1``: the production Stage-B runner
(``stage-b-ceremony/stage-b-runner.py``) builds the compiler ``images``
inventory exclusively from the frozen-22 ``stage.snapshots``, so the successor
Deployments rendered from ``services.yaml`` (``voice-gameintegration``,
``voice-p3-principal-jwks``, and -- card OPS-STG-SUCCESSOR-ADMISSION-R1-V1
blocker 1 -- ``voice-admin`` rendered from ``deploy/staging/admin.yaml`` via
frontend_objects) arrive unpinned and the R1-anchored compiler halts at the
declared-inventory check (``rollout_compile_unenrolled_deployment``).

The fix is a pure successor-pin derivation (``successor_image_pins``) that the
runner merges into its ``images`` inventory before invoking ``compiler.main``.

These tests are repo-side only (no cluster, no network, no node). They load the
frozen runner via importlib -- its top level imports only stdlib and ``wire()``
is not called at import time -- and exercise the successor-pin contract plus the
compiler boundary it must satisfy. ``successor_image_pins`` is self-contained
(local imports, a specific Blocked token) so it is testable without ``wire()``.
"""
import hashlib
import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path

import compiler
import source_plan
from controller import Blocked

HERE = Path(__file__).resolve().parent                                    # scripts/staging/nats-rollout-preservation
RUNNER = HERE.parent / 'stage-b-ceremony' / 'stage-b-runner.py'
AUX_MODULE = HERE.parent.parent / 'deploy' / 'staging_p3_auxiliary_image.py'   # scripts/deploy/...
NGINX_FIXTURES = HERE / 'fixtures' / 'qualified-nginx'

GI = 'voice-gameintegration'
P3 = 'voice-p3-principal-jwks'
ADMIN = 'voice-admin'
GI_KEY = GI + '/gameintegration'
P3_KEY = P3 + '/jwks'
ADMIN_KEY = ADMIN + '/admin'
REL_MOD = 'scripts/deploy/staging_p3_auxiliary_image.py'
REL_FIX = 'scripts/staging/nats-rollout-preservation/fixtures/qualified-nginx/'


def _load_runner():
    # The runner top level imports only stdlib; wire() runs inside run().
    spec = importlib.util.spec_from_file_location('stage_b_runner_under_test', RUNNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_source(root):
    """Minimal captured-source tree: the nginx aux module + qualified fixture."""
    src = root / 'source'
    (src / 'scripts' / 'deploy').mkdir(parents=True)
    (src / REL_FIX).mkdir(parents=True)
    shutil.copyfile(AUX_MODULE, src / REL_MOD)
    for name in ('index.json', 'manifest.json', 'config.json'):
        shutil.copyfile(NGINX_FIXTURES / name, src / (REL_FIX + name))
    return src


def _approved(src, gi_digest, admin_digest):
    source_files = {REL_MOD: hashlib.sha256((src / REL_MOD).read_bytes()).hexdigest()}
    for name in ('index.json', 'manifest.json', 'config.json'):
        source_files[REL_FIX + name] = hashlib.sha256((src / (REL_FIX + name)).read_bytes()).hexdigest()
    return {'images': {'gameintegration': gi_digest, 'admin': admin_digest}, 'source_files': source_files}


def _gi_deployment():
    return {'apiVersion': 'apps/v1', 'kind': 'Deployment',
            'metadata': {'name': GI, 'namespace': 'voice-staging'},
            'spec': {'replicas': 1, 'template': {'spec': {'containers': [
                {'name': 'gameintegration', 'image': 'IMAGE_PLACEHOLDER'}]}}}}


def _admin_deployment():
    # The live voice-admin workload renders its single container under the
    # name 'admin' (deploy/staging/admin.yaml via frontend_objects), so the
    # successor pin key is 'voice-admin/admin'.
    return {'apiVersion': 'apps/v1', 'kind': 'Deployment',
            'metadata': {'name': ADMIN, 'namespace': 'voice-staging'},
            'spec': {'replicas': 1, 'template': {'spec': {'containers': [
                {'name': 'admin', 'image': 'IMAGE_PLACEHOLDER'}]}}}}


class SuccessorPinTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runner = _load_runner()
        self.gi_digest = 'ghcr.io/poryadok/voiceroot/gameintegration@sha256:' + 'a' * 64
        self.admin_digest = 'ghcr.io/poryadok/voiceroot/admin@sha256:' + 'e' * 64

    def test_successor_pins_derive_and_satisfy_compiler_contract(self):
        src = _fake_source(self.root)
        approved = _approved(src, self.gi_digest, self.admin_digest)
        pins = self.runner.successor_image_pins(approved, src)
        self.assertEqual(set(pins), {GI_KEY, P3_KEY, ADMIN_KEY})
        self.assertEqual(pins[GI_KEY], self.gi_digest)
        self.assertEqual(pins[ADMIN_KEY], self.admin_digest)
        # The foreign nginx pin must satisfy the principal-publisher contract.
        self.assertEqual(source_plan.principal_publisher_image(pins[P3_KEY]), pins[P3_KEY])

    def test_missing_gameintegration_is_fail_closed(self):
        src = _fake_source(self.root)
        approved = _approved(src, self.gi_digest, self.admin_digest)
        del approved['images']['gameintegration']
        with self.assertRaises(Blocked):
            self.runner.successor_image_pins(approved, src)

    def test_malformed_gameintegration_digest_is_fail_closed(self):
        src = _fake_source(self.root)
        approved = _approved(src, 'gameintegration:latest', self.admin_digest)  # not a digest pin
        with self.assertRaises(Blocked):
            self.runner.successor_image_pins(approved, src)

    def test_missing_admin_is_fail_closed(self):
        # Blocker 1 (OPS-STG-SUCCESSOR-ADMISSION-R1-V1): voice-admin is absent
        # from the frozen-22 snapshots; without its derived pin the compiler
        # halts at rollout_compile_unenrolled_deployment. A missing admin
        # capture must fail closed, never fall back to an unpinned render.
        src = _fake_source(self.root)
        approved = _approved(src, self.gi_digest, self.admin_digest)
        del approved['images']['admin']
        with self.assertRaises(Blocked):
            self.runner.successor_image_pins(approved, src)

    def test_malformed_admin_digest_is_fail_closed(self):
        src = _fake_source(self.root)
        approved = _approved(src, self.gi_digest, 'admin:latest')  # not a digest pin
        with self.assertRaises(Blocked):
            self.runner.successor_image_pins(approved, src)

    def test_tampered_nginx_fixture_is_fail_closed(self):
        src = _fake_source(self.root)
        approved = _approved(src, self.gi_digest, self.admin_digest)
        # Tamper with the captured manifest WITHOUT updating approved['source_files'].
        # The drift is caught by the full-tree-manifest cross-check (runner), with the
        # captured module's own digest constants as a second line of defense -- so this
        # test does NOT uniquely attribute the cross-check loop (see the module-tamper
        # test below for that). It still pins the end-to-end fail-closed behavior.
        bad = src / (REL_FIX + 'manifest.json')
        bad.write_bytes(bad.read_bytes() + b' ')
        with self.assertRaises(Blocked):
            self.runner.successor_image_pins(approved, src)

    def test_tampered_nginx_module_is_fail_closed(self):
        # Uniquely attributes the full-tree-manifest cross-check: the cross-check is
        # the ONLY guard authenticating the bytes of the module that get exec'd. Swap
        # the captured nginx module for a forged one that would return a regex-valid
        # pin, while approved['source_files'][REL_MOD] still records the ORIGINAL
        # module hash. The cross-check must raise Blocked. If the cross-check loop
        # were removed, the forged module would exec and return a pin (no exception),
        # so this test would fail -- proving the loop's attribution (a swapped module
        # cannot forge an nginx pin past the regex).
        src = _fake_source(self.root)
        approved = _approved(src, self.gi_digest, self.admin_digest)
        original_module_hash = approved['source_files'][REL_MOD]
        forged = (b"def validate(index, manifest, config):\n"
                  b"    return {'image_ref': 'docker.io/library/nginx@sha256:' + 'c' * 64}\n")
        (src / REL_MOD).write_bytes(forged)
        # Sanity: the tampered module bytes genuinely diverge from the recorded manifest.
        self.assertNotEqual(original_module_hash,
                            hashlib.sha256((src / REL_MOD).read_bytes()).hexdigest())
        with self.assertRaises(Blocked):
            self.runner.successor_image_pins(approved, src)

    def test_missing_nginx_module_is_fail_closed(self):
        src = _fake_source(self.root)
        approved = _approved(src, self.gi_digest, self.admin_digest)
        (src / REL_MOD).unlink()
        with self.assertRaises(Blocked):
            self.runner.successor_image_pins(approved, src)

    def test_frozen22_only_images_halts_compiler_on_successor(self):
        # The production collision: a rendered successor Deployment with NO
        # successor pin in `images` halts at the declared-inventory check.
        src = _fake_source(self.root)
        frozen_images = {'voice-gateway/gateway': 'example.invalid/gateway@sha256:' + 'b' * 64}
        with self.assertRaisesRegex(Blocked, 'rollout_compile_unenrolled_deployment'):
            compiler.compile_target(src, [_gi_deployment()], 'example.invalid', 'b' * 40,
                                    'images-only', ['gateway'], frozen_images,
                                    {'streams': [], 'consumer_pairs': []}, {'voice-gateway'}, [])

    def test_successor_pins_unblock_compiler(self):
        # The fix: with the derived successor pin the same rendered successor
        # Deployment compiles (declared-inventory check passes, pin loop binds).
        src = _fake_source(self.root)
        approved = _approved(src, self.gi_digest, self.admin_digest)
        pins = self.runner.successor_image_pins(approved, src)
        images = {GI_KEY: pins[GI_KEY]}
        pack = compiler.compile_target(src, [_gi_deployment()], 'example.invalid', 'b' * 40,
                                       'images-only', ['gameintegration'], images,
                                       {'streams': [], 'consumer_pairs': []}, set(), [])
        self.assertEqual(pack['target']['images'], images)

    def test_admin_pin_unblocks_compiler(self):
        # Blocker-1 end-to-end shape: the voice-admin Deployment rendered from
        # the captured source (container name 'admin') halts unpinned, and the
        # derived 'voice-admin/admin' pin lets the same deployment compile.
        src = _fake_source(self.root)
        approved = _approved(src, self.gi_digest, self.admin_digest)
        pins = self.runner.successor_image_pins(approved, src)
        # Unpinned render (empty declared inventory) halts at the compiler gate.
        with self.assertRaisesRegex(Blocked, 'rollout_compile_unenrolled_deployment'):
            compiler.compile_target(src, [_admin_deployment()], 'example.invalid', 'b' * 40,
                                    'images-only', ['admin'], {},
                                    {'streams': [], 'consumer_pairs': []}, set(), [])
        images = {ADMIN_KEY: pins[ADMIN_KEY]}
        pack = compiler.compile_target(src, [_admin_deployment()], 'example.invalid', 'b' * 40,
                                       'images-only', ['admin'], images,
                                       {'streams': [], 'consumer_pairs': []}, set(), [])
        self.assertEqual(pack['target']['images'], images)


if __name__ == '__main__':
    unittest.main()
