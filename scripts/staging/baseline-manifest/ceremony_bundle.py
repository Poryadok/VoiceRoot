"""M11 full-tree ceremony bundle builder — the sha-pinned offline archive.

Plan: ``.agent/execplans/EXECPLAN_stg_baseline_m11_ceremony_20261218.md``
(§3.1, full-tree successor composition). Precedent:
``nats-rollout-preservation/bundle.py`` (owner-supplied ELF binaries,
symlink-source refusal, sorted capture manifest, USTAR tar, sorted members,
mode 0o400, launcher-template instantiation, printed bundle sha).

The bundle is the COMPLETE current-repo runtime tree that replaces
``installed/code`` wholesale through the ``--upgrade-idle-baseline-manifest-v1``
custody route (``installer.py:_upgrade_code``). It is NOT the old flat
9-file package: the launcher extracts the tree and execs the bundle's OWN
``nats-rollout-preservation/installer.py``, which requires the sibling
``nats-known-baseline/`` tree and the whole import closure.

The reviewed inventory is ``baseline_manifest_successor_fixture.json``
(member -> sha256, 108 members). The builder is repo-side ONLY — it is not
a member, never ships inside the bundle, performs no cluster I/O, and is
never run on the node. It verifies every member against the fixture
fail-closed: a missing file, a symlink source, a drifted byte, a non-ELF or
missing node binary, or a missing/invalid fixture refuses the build BEFORE
the output directory is touched, so a refused build never leaves an artifact.

The three node binaries (``kernel``, ``bootstrap-renewer``,
``story-current4-probe``) are owner-supplied arguments (they are node
artifacts, not repo files); bundle.py precedent validates ELF magic and size,
then the fixture pins the exact reviewed bytes.

Determinism: the same sources + binaries produce a byte-identical tar (no
mtimes, no uid/gid, sorted members, USTAR). ``CEREMONY_BUNDLE_SHA256`` and
``CEREMONY_CAPTURE_MANIFEST_SHA256`` are the owner-side bookkeeping recorded
alongside the P3 receipt; the node installer verifies the member-set, the
target projection, and the executing installer bytes — never the raw tar
format.
"""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

BUNDLE_NAME = 'ceremony-bundle.tar'
LAUNCHER_NAME = 'root-launch-baseline-manifest.sh'

#: Fixture and launcher template live under the rollout subtree (the
#: installer that binds them owns them); both are resolved relative to the
#: repo-side source root (``scripts/staging/``).
FIXTURE_RELPATH = 'nats-rollout-preservation/baseline_manifest_successor_fixture.json'
TEMPLATE_RELPATH = 'nats-rollout-preservation/root-launch-baseline-manifest.template.sh'

#: The three node binaries are owner-supplied (not repo files). Maps the
#: fixture member name to the ``build()`` parameter that carries its path.
BINARY_MEMBERS = {
    'nats-known-baseline/kernel': 'kernel',
    'nats-rollout-preservation/bootstrap-renewer': 'renewer',
    'nats-rollout-preservation/story-current4-probe': 'story_probe',
}
_BINARY_MAX = 32 << 20


class BundleError(Exception):
    """A build refusal: one reason token, never a partial artifact."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _load_fixture(source, fixture):
    path = Path(fixture) if fixture is not None else source / FIXTURE_RELPATH
    if not path.is_file():
        raise BundleError('bundle_fixture_missing')
    try:
        binding = json.loads(path.read_bytes())
    except (ValueError, UnicodeDecodeError):
        raise BundleError('bundle_fixture_invalid')
    if not isinstance(binding, dict) or not binding:
        raise BundleError('bundle_fixture_invalid')
    return binding


def _read_binary(path, wanted):
    if not path.is_file():
        raise BundleError('bundle_binary_missing')
    raw = path.read_bytes()
    if not raw.startswith(b'\x7fELF') or not 0 < len(raw) <= _BINARY_MAX:
        raise BundleError('bundle_binary_not_elf')
    if hashlib.sha256(raw).hexdigest() != wanted:
        raise BundleError('bundle_member_drift')
    return raw


def build(kernel, output, renewer, story_probe, *, source=None, fixture=None):
    """Build ``<output>/ceremony-bundle.tar`` + the instantiated launcher.

    ``kernel`` / ``renewer`` / ``story_probe`` are owner-supplied paths to the
    three node binaries. ``source`` defaults to this module's repo-side source
    root (``scripts/staging/``); ``fixture`` defaults to the reviewed successor
    fixture under ``source``. Returns the two shas. Every refusal happens
    before the output directory is touched.
    """
    source = (Path(source) if source is not None
              else Path(__file__).resolve().parents[1])
    output = Path(output)
    binding = _load_fixture(source, fixture)
    binaries = {
        'nats-known-baseline/kernel': Path(kernel),
        'nats-rollout-preservation/bootstrap-renewer': Path(renewer),
        'nats-rollout-preservation/story-current4-probe': Path(story_probe),
    }

    contents = {}
    for member, wanted in sorted(binding.items()):
        if member in binaries:
            raw = _read_binary(binaries[member], wanted)
        else:
            path = source / member
            if path.is_symlink():
                raise BundleError('bundle_source_symlink')
            if not path.is_file():
                raise BundleError('bundle_source_missing')
            raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != wanted:
            raise BundleError('bundle_member_drift')
        contents[member] = raw

    manifest = {name: hashlib.sha256(data).hexdigest()
                for name, data in contents.items()}
    # Sorted compact JSON: the node parses it, it never re-serializes, and
    # compact separators remove whitespace ambiguity from the pinned bytes.
    manifest_bytes = json.dumps(manifest, sort_keys=True,
                                separators=(',', ':')).encode()
    contents['capture-manifest.json'] = manifest_bytes

    result = io.BytesIO()
    with tarfile.open(fileobj=result, mode='w',
                      format=tarfile.USTAR_FORMAT) as archive:
        for name, data in sorted(contents.items()):
            member = tarfile.TarInfo(name)
            member.size = len(data)
            member.mode = 0o400
            archive.addfile(member, io.BytesIO(data))
    bundle = result.getvalue()
    bundle_sha = hashlib.sha256(bundle).hexdigest()
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()

    # Launcher instantiation: the three build-time placeholders are pinned
    # here; ``__CEREMONY_BUNDLE_PATH__`` is the node-side location of the tar
    # and is filled by the owner at execution time (owner-package Step 1).
    template_path = source / TEMPLATE_RELPATH
    if not template_path.is_file():
        raise BundleError('bundle_template_missing')
    template = template_path.read_text()
    launcher = (template
                .replace('__CEREMONY_BUNDLE_SHA256__', bundle_sha)
                .replace('__CEREMONY_BUNDLE_BYTES__', str(len(bundle)))
                .replace('__CEREMONY_BUNDLE_FILES__', repr(sorted(contents))))

    output.mkdir(parents=True, exist_ok=True)
    (output / BUNDLE_NAME).write_bytes(bundle)
    (output / LAUNCHER_NAME).write_text(launcher, newline='\n')
    print('CEREMONY_BUNDLE_SHA256=' + bundle_sha)
    print('CEREMONY_CAPTURE_MANIFEST_SHA256=' + manifest_sha)
    return {'bundle_sha256': bundle_sha,
            'capture_manifest_sha256': manifest_sha}


if __name__ == '__main__':
    if len(sys.argv) != 5:
        raise SystemExit('usage: ceremony_bundle.py LINUX_KERNEL OUTPUT_DIR '
                         'LINUX_BOOTSTRAP_RENEWER LINUX_STORY_PROBE')
    build(*sys.argv[1:5])
