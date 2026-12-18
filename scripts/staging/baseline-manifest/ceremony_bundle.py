"""M11 / P2 ceremony bundle builder — the sha-pinned offline code archive.

Plan: ``.agent/execplans/PLAN_m11_p2_ceremony_runner_20261218.md``
("Bundle builder" section). Precedent: ``nats-rollout-preservation/bundle.py``
(explicit reviewed file tuple, symlink-source refusal, sorted capture
manifest, USTAR tar, sorted members, mode 0o400, printed bundle sha).

The bundle is the node-facing artifact of the M11 bundle route (runbook
section 3, route ``--upgrade-idle-baseline-manifest-v1``): the owner
builds it repo-side, records the two printed shas, and installs the tar
through the owner-gated P3 custody transition. The node NEVER rebuilds
the bundle — rebuilding node-side would break the pin story.

Determinism: the same sources produce a byte-identical tar (no mtimes,
no uid/gid, sorted members, USTAR). ``CEREMONY_CAPTURE_MANIFEST_SHA256``
is the ``ceremony_runner.py --pin`` value; ``CEREMONY_BUNDLE_SHA256`` is
owner-side bookkeeping recorded alongside the P3 receipt (the runner
never sees the tar).

Boundaries: this module is repo-side only — it is NOT part of
:data:`RUNTIME_FILES` and never ships inside the bundle. It performs no
cluster I/O and is never run on the node.
"""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile

#: The explicit reviewed runtime inventory (plan Q1, decided): the
#: package's runtime modules + the reviewed frozen records. Includes
#: ``waivers.py`` (waiver verification is ceremony-side per M11; the
#: module is not in ceremony_cli's import chain — only ``waivers_test.py``
#: imports it — but bundling it avoids a silent package shrink).
#: Excludes ``ceremony_bundle.py`` (repo-side build tool; the node never
#: rebuilds), the test modules, and the README (bundle.py precedent:
#: code + data only). The drift guard in ``ceremony_bundle_test.py``
#: fails when the package gains a runtime module missing from here.
RUNTIME_FILES = (
    'archive.py',
    'baseline_runner.py',
    'capture.py',
    'ceremony_cli.py',
    'ceremony_runner.py',
    'drift.py',
    'loader.py',
    'waivers.py',
    'frozen-records.json',
)

BUNDLE_NAME = 'ceremony-bundle.tar'


class BundleError(Exception):
    """A build refusal: one reason token, never a partial artifact."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def build(output, source=None):
    """Build ``<output>/ceremony-bundle.tar``; return the two shas.

    ``source`` defaults to this module's package directory. Refusals
    (``bundle_source_missing`` / ``bundle_source_symlink``) happen
    before the output directory is touched, so a refused build never
    leaves a stale tar behind.
    """
    source = (Path(source) if source is not None
              else Path(__file__).resolve().parent)
    output = Path(output)
    contents = {}
    for name in RUNTIME_FILES:
        path = source / name
        if path.is_symlink():
            raise BundleError('bundle_source_symlink')
        if not path.is_file():
            raise BundleError('bundle_source_missing')
        contents[name] = path.read_bytes()
    manifest = {name: hashlib.sha256(data).hexdigest()
                for name, data in contents.items()}
    # Sorted compact JSON (plan; the frozen bundle.py:63 precedent is
    # sorted — compact separators remove whitespace ambiguity from the
    # pinned bytes; the runner parses, it does not re-serialize).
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
    output.mkdir(parents=True, exist_ok=True)
    (output / BUNDLE_NAME).write_bytes(bundle)
    print('CEREMONY_BUNDLE_SHA256=' + bundle_sha)
    print('CEREMONY_CAPTURE_MANIFEST_SHA256=' + manifest_sha)
    return {'bundle_sha256': bundle_sha,
            'capture_manifest_sha256': manifest_sha}


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: ceremony_bundle.py OUTPUT_DIR')
    build(sys.argv[1])