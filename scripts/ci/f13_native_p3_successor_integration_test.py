"""Real-Git successor qualification fixtures, explicitly not producer admission.

Run against an isolated clone with the candidate carrier committed above R.
Detached commit-tree objects are fixture events and never alter shared refs.
These fixtures explicitly exercise historical v2 qualification; public current
qualification must reject their restored historical context on an H9 checkout.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import importlib.util
from types import SimpleNamespace
from unittest.mock import patch

import f13_native_p3_authority as authority
import f13_native_p3_source as legacy
import f13_native_p3_successor as successor

ROOT = Path(__file__).resolve().parents[2]
BASE = '288e6a4fb963b3d5775f885e14ecfda1b603a4ff'
# Catalog documentation merged after the v3 documentation authority record.
# This pin is used only to construct the private historical test fixture.
CATALOG_DOCUMENT_COMMIT = 'eaa4c1a30921cea1f030ee53de89c71695cbfc87'
# Accepted PR #973 cold-start documentation, only for private v2 fixtures.
COLD_START_DOCUMENT_COMMIT = '9bb0f3306e04e15fffcd899df21dd4094fa11b0c'
COLD_START_DOCUMENT_ENTRY = {'mode': '100644', 'type': 'blob',
                             'oid': 'c188c69aadd32f189ed80cf3ab9682f589442a24'}
# Independently reviewed by Marusya-142 for private historical restoration only.
# The added owning-service contracts are substantive; no current/runtime authority.
COMMUNITY_ROLE_DOCUMENT_COMMIT = '8c6557ae11ee53212c082d3708263e701c20e974'
COMMUNITY_ROLE_DOCUMENT_ENTRY = {'mode': '100644', 'type': 'blob',
                                 'oid': '43217ef76502773259ab12f64baf5c097c8fb84a'}
# Exact merged PR #1249 account-ban lease documentation (chunked account bans
# within the admission observation lease), for this private historical fixture
# only. Neither prior content nor disconnected history is admitted by this
# tuple; no current/runtime authority.
BAN_LEASE_DOCUMENT_COMMIT = '7bd9d871511f8c51c2a83955cb9dd9d34f8d7cf0'
BAN_LEASE_DOCUMENT_ENTRY = {'mode': '100644', 'type': 'blob',
                            'oid': '0c58abff063a691ab95e7de2b1caa71e545122dd'}
AUDIO_DATA_STORES_COMMIT = '1c3c9630b2f61e22c6e8579290b3443f0425eaa1'
AUDIO_DATA_STORES_ENTRY = {'mode': '100644', 'type': 'blob',
                           'oid': 'af464029d432a499f58db19b6fa440fb5c0c0d7c'}
# Exact PR #1124's reviewed message-history cursor documentation, for this private
# historical fixture only. Neither subsequent content nor disconnected history
# is admitted by this tuple.
CURSORS_DATA_STORES_COMMIT = 'ccf31ff9fbe75608a5088787c3ab16a7d5640101'
CURSORS_DATA_STORES_ENTRY = {'mode': '100644', 'type': 'blob',
                             'oid': 'a5aecd4103c9a19b776dd144413ea4b90a77b84a'}
DATA_STORES_COMMIT = 'f3a0ac5dc372379b4d175655fb612b917a408948'
# The reviewed catalog/message-view documentation carried by the A1 aggregate.
# This remains a test-fixture source tuple, never production authority.
CATALOG_DATA_STORES_COMMIT = '04f1390e94c2285b20f2a208a55b1ee4b35facab'
# D1's independently reviewed terminal-routing documentation union (BATCH-D1
# c6/c7). Admit only this exact fixture source entry and its reviewed ancestry.
D1_DATA_STORES_COMMIT = '27dc90d3ac34aeda2dfe297932542d1aeacd5162'
D1_DATA_STORES_ENTRY = {'mode': '100644', 'type': 'blob',
                        'oid': 'f5c2326acba40feceffcb2dff5b3dd92f6d4581c'}
# C2 composition SOURCE CLEAR (BATCH-C2 c6): exact account/catalog union.
# The earlier eb6e6c86 document differs; it grants no implicit tuple admission.
C2_DATA_STORES_COMMIT = '91ec85e27774d5110a16b2082c10ae1cd970822e'
C2_DATA_STORES_ENTRY = {'mode': '100644', 'type': 'blob',
                        'oid': '1896bde4e985be99d353d76d1f778e9dbf019c3d'}
# Exact normal C2-master/D1 documentation union. Private fixture input only;
# neither a path exemption nor authority for a future documentation change.
D1_C2_DATA_STORES_COMMIT = 'c8b1ae98352b3b652cff489f5d57c2e123b24ce1'
D1_C2_DATA_STORES_ENTRY = {'mode': '100644', 'type': 'blob',
                           'oid': 'ce85c7a0de1184a4a667666cca95d7e5f304c694'}
# PR #1016's exact merged Story/File inventory documentation, for this private
# historical fixture only. Neither subsequent content nor disconnected history
# is admitted by this tuple.
INVENTORY_DATA_STORES_COMMIT = '0a65f54010e834fcdea5ee0d0d64844c1889f158'
INVENTORY_DATA_STORES_ENTRY = {'mode': '100644', 'type': 'blob',
                               'oid': 'c5b521a5919ce7f513b1ca3161c8dab4be657771'}
# Reviewed process-restart test, restored only in detached historical fixtures.
JWKS_FIXTURE_PATH = 'src/backend/voice/jwks_recovery_test.go'
JWKS_FIXTURE_SOURCE = 'f2fa9d02c79983ca76d3b3a84088f66b265f027f'
JWKS_CURRENT_ENTRY = {'mode': '100644', 'type': 'blob',
                      'oid': '40eddc5f7b9f5091fb56173d0a37078b3cdb1548'}
JWKS_HISTORICAL_ENTRY = {'mode': '100644', 'type': 'blob',
                         'oid': '54c87f1450650038b561dd109c034bbc78b7b6ba'}
CATALOG_VOICE_PATHS = frozenset(
    'src/backend/voice/pb/voice/' + service + '/v1/catalog_assets' + suffix + '.pb.go'
    for service in ('chat', 'file') for suffix in ('', '_grpc'))
INVENTORY_VOICE_PATHS = frozenset({
    'src/backend/voice/pb/voice/common/v1/reference_inventory.pb.go',
    'src/backend/voice/pb/voice/story/v1/reference_inventory.pb.go',
    'src/backend/voice/pb/voice/story/v1/reference_inventory_grpc.pb.go',
})

# Marusya-142 independently reproduced this complete generated closure from
# its pinned protos. Removal is private fixture construction, never authority.
MULTI_OWNER_INVENTORY_SOURCE = '1cc1d46023bd31c473136fa285446ba30e9ef99a'
MULTI_OWNER_INVENTORY_ENTRIES = {
    'src/backend/voice/pb/voice/' + name: {'mode': '100644', 'type': 'blob', 'oid': oid}
    for name, oid in (
        ('common/v1/reference_inventory.pb.go', '3d8918d448ab7c7c50e798f689fdb4862944ebaa'),
        ('messaging/v1/reference_inventory.pb.go', '9c80d62ca8592f302d50ba638037665d35264e07'),
        ('messaging/v1/reference_inventory_grpc.pb.go', 'ebb0f17c392ede2d83407b94deaf68495919578c'),
        ('story/v1/reference_inventory.pb.go', 'b505d59b968af59177acd22ad5161a748d48efcc'),
        ('story/v1/reference_inventory_grpc.pb.go', '06656fe9cd9478cbacde07b63eacb6b32bef5035'))}
MULTI_OWNER_INVENTORY_VOICE_PATHS = frozenset(MULTI_OWNER_INVENTORY_ENTRIES)

# Exact PR #1048 generated User custody files, for detached v2 fixture
# reconstruction only. This does not grant current or producer authority.
USER_CUSTODY_VOICE_SOURCE = 'e97c16b56d19c94e03f5a4735df23dd5b0c7bd25'
USER_CUSTODY_VOICE_ENTRIES = {
    'src/backend/voice/pb/voice/user/v1/user_source_custody.pb.go':
        {'mode': '100644', 'type': 'blob', 'oid': 'f45d295e4c17f7141337b442e9249905fd14efce'},
    'src/backend/voice/pb/voice/user/v1/user_source_custody_grpc.pb.go':
        {'mode': '100644', 'type': 'blob', 'oid': 'c44ab6964525e08f06aca22fa0612594adb8940f'},
}

# Exact PR #1127 generated Auth profile authority clients, for detached v2 fixture
# reconstruction only. This does not grant current or producer authority.
AUTH_PROFILE_VOICE_SOURCE = 'a924ae229cdce3cf17ce5f86b1303ad7f8b34dd8'
AUTH_PROFILE_VOICE_ENTRIES = {
    'src/backend/voice/pb/voice/user/v1/auth_profile_authority.pb.go':
        {'mode': '100644', 'type': 'blob', 'oid': '1bd2e60f8c8aed05bb81a63afe287757bb5556cc'},
    'src/backend/voice/pb/voice/user/v1/auth_profile_authority_grpc.pb.go':
        {'mode': '100644', 'type': 'blob', 'oid': '381f07f696dc43b8b1537de24d23649f6963cb71'},
}


def git(*args, data=None, env=None):
    return subprocess.check_output(['git', '-C', str(ROOT), *args], input=data, env=env).decode().strip()


def reviewed_cold_start_document(source):
    document = 'docs/microservices/space-service.md'
    for reviewed, expected in (
            (COLD_START_DOCUMENT_COMMIT, COLD_START_DOCUMENT_ENTRY),
            (COMMUNITY_ROLE_DOCUMENT_COMMIT, COMMUNITY_ROLE_DOCUMENT_ENTRY),
            (BAN_LEASE_DOCUMENT_COMMIT, BAN_LEASE_DOCUMENT_ENTRY)):
        ancestor = subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', reviewed, source],
            capture_output=True).returncode == 0
        if (ancestor and legacy.entry(ROOT, source, document) == expected
                and legacy.entry(ROOT, reviewed, document) == expected):
            return True
    return False


def release_source_module():
    try:
        import f13_release_source as release
    except ModuleNotFoundError as error:
        if error.name != 'f13_release_source':
            raise
        return None
    return release

def current_source_module():
    try:
        import f13_current_source as current
    except ModuleNotFoundError as error:
        if error.name != 'f13_current_source':
            raise
        return None
    return current


def reviewed_v5_source(source):
    """Return source-only reviewed facts, never an event or admission grant."""
    release=release_source_module()
    if release is None or not release.applicable(ROOT,source):
        return None
    production=release.production_record(ROOT)
    native=release.load_native(ROOT)
    reviewed=release.FOUNDATION_BASE
    legacy.require(native['version']==release.NATIVE_VERSION
        and production['source']==native['source']==reviewed,'v2_fixture_v5_source_binding')
    legacy.require(subprocess.run(['git','-C',str(ROOT),'merge-base','--is-ancestor',reviewed,source],
        capture_output=True).returncode==0,'v2_fixture_v5_source_ancestry')
    return reviewed,native


def reviewed_v5_stores_entry(reviewed,native):
    stores='docs/DATA_STORES.md'
    rows=[row for row in native['projection'] if row['path']==stores]
    legacy.require(len(rows)==1,'v2_fixture_v5_exact_stores_projection')
    expected=rows[0]['after']
    legacy.require(isinstance(expected,dict) and set(expected)=={'mode','type','oid'}
        and expected['mode']=='100644' and expected['type']=='blob'
        and legacy.entry(ROOT,reviewed,stores)==expected,'v2_fixture_v5_reviewed_stores_entry')
    return expected


def reviewed_stores_source(source):
    stores = 'docs/DATA_STORES.md'
    actual = legacy.entry(ROOT, source, stores)
    if actual == AUDIO_DATA_STORES_ENTRY and legacy.entry(
            ROOT, AUDIO_DATA_STORES_COMMIT, stores) == AUDIO_DATA_STORES_ENTRY:
        return subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
             AUDIO_DATA_STORES_COMMIT, source], capture_output=True).returncode == 0
    if actual == INVENTORY_DATA_STORES_ENTRY and legacy.entry(
            ROOT, INVENTORY_DATA_STORES_COMMIT, stores) == INVENTORY_DATA_STORES_ENTRY:
        return subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
             INVENTORY_DATA_STORES_COMMIT, source], capture_output=True).returncode == 0
    for reviewed in (DATA_STORES_COMMIT, CATALOG_DATA_STORES_COMMIT):
        ancestor = subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', reviewed, source],
            capture_output=True).returncode == 0
        if ancestor and actual == legacy.entry(ROOT, reviewed, stores):
            return True
    if actual == D1_C2_DATA_STORES_ENTRY and legacy.entry(
            ROOT, D1_C2_DATA_STORES_COMMIT, stores) == D1_C2_DATA_STORES_ENTRY:
        return subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
             D1_C2_DATA_STORES_COMMIT, source], capture_output=True).returncode == 0
    if actual == D1_DATA_STORES_ENTRY and legacy.entry(
            ROOT, D1_DATA_STORES_COMMIT, stores) == D1_DATA_STORES_ENTRY:
        return subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
             D1_DATA_STORES_COMMIT, source], capture_output=True).returncode == 0
    ancestor = subprocess.run(
        ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', C2_DATA_STORES_COMMIT, source],
        capture_output=True).returncode == 0
    if (ancestor and actual == C2_DATA_STORES_ENTRY
            and legacy.entry(ROOT, C2_DATA_STORES_COMMIT, stores) == C2_DATA_STORES_ENTRY):
        return True
    if actual == CURSORS_DATA_STORES_ENTRY and legacy.entry(
            ROOT, CURSORS_DATA_STORES_COMMIT, stores) == CURSORS_DATA_STORES_ENTRY:
        return subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
             CURSORS_DATA_STORES_COMMIT, source], capture_output=True).returncode == 0
    verified=reviewed_v5_source(source)
    if verified is None:
        return False
    reviewed,native=verified
    expected=reviewed_v5_stores_entry(reviewed,native)
    return actual==expected and subprocess.run(
        ['git','-C',str(ROOT),'merge-base','--is-ancestor',reviewed,source],capture_output=True).returncode==0


def reviewed_catalog_voice_additions(source, record):
    prefix = 'src/backend/voice/'
    expected = {name for name in legacy.tree(str(ROOT), record['source']) if name.startswith(prefix)}
    actual = {name for name in legacy.tree(str(ROOT), source) if name.startswith(prefix)}
    added = actual - expected
    legacy.require(not expected - actual, 'v2_fixture_unreviewed_voice_source')
    verified=reviewed_v5_source(source)
    if verified is not None:
        reviewed,_=verified
        reviewed_tree=legacy.tree(str(ROOT),reviewed)
        source_tree=legacy.tree(str(ROOT),source)
        reviewed_paths={name for name in reviewed_tree if name.startswith(prefix)}
        custody_ancestor = subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
             USER_CUSTODY_VOICE_SOURCE, source], capture_output=True).returncode == 0
        custody_paths = set(USER_CUSTODY_VOICE_ENTRIES) if custody_ancestor else set()
        if custody_ancestor:
            custody_tree = legacy.tree(str(ROOT), USER_CUSTODY_VOICE_SOURCE)
            custody_voice_paths = {name for name in custody_tree if name.startswith(prefix)}
            legacy.require(custody_voice_paths == reviewed_paths | custody_paths
                and all(custody_tree.get(name) == entry and source_tree.get(name) == entry
                        for name, entry in USER_CUSTODY_VOICE_ENTRIES.items()),
                'v2_fixture_unreviewed_voice_source')
        auth_ancestor = subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
             AUTH_PROFILE_VOICE_SOURCE, source], capture_output=True).returncode == 0
        auth_paths = set(AUTH_PROFILE_VOICE_ENTRIES) if auth_ancestor else set()
        if auth_ancestor:
            auth_tree = legacy.tree(str(ROOT), AUTH_PROFILE_VOICE_SOURCE)
            auth_voice_paths = {name for name in auth_tree if name.startswith(prefix)}
            legacy.require(auth_voice_paths == reviewed_paths | custody_paths | auth_paths
                and all(auth_tree.get(name) == entry and source_tree.get(name) == entry
                        for name, entry in AUTH_PROFILE_VOICE_ENTRIES.items()),
                'v2_fixture_unreviewed_voice_source')
        legacy.require(not expected-reviewed_paths and added==(reviewed_paths-expected) | custody_paths | auth_paths,
            'v2_fixture_unreviewed_voice_source')
        legacy.require(all(reviewed_tree[name]['mode']=='100644' and reviewed_tree[name]['type']=='blob'
            and source_tree[name]==reviewed_tree[name] for name in added-custody_paths-auth_paths),'v2_fixture_unreviewed_voice_source')
        return added
    if not added:
        catalog_ancestor = subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
             CATALOG_DATA_STORES_COMMIT, source], capture_output=True).returncode == 0
        legacy.require(not catalog_ancestor, 'v2_fixture_unreviewed_voice_source')
        return added
    inventory_ancestor = subprocess.run(
        ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', INVENTORY_DATA_STORES_COMMIT, source],
        capture_output=True).returncode == 0
    multi_owner_ancestor = subprocess.run(
        ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', MULTI_OWNER_INVENTORY_SOURCE, source],
        capture_output=True).returncode == 0
    inventory_paths = (MULTI_OWNER_INVENTORY_VOICE_PATHS if multi_owner_ancestor else
                       INVENTORY_VOICE_PATHS if inventory_ancestor else frozenset())
    inventory_source = MULTI_OWNER_INVENTORY_SOURCE if multi_owner_ancestor else INVENTORY_DATA_STORES_COMMIT
    expected_added = CATALOG_VOICE_PATHS | inventory_paths
    legacy.require(added == expected_added, 'v2_fixture_unreviewed_voice_source')
    for paths, reviewed in ((CATALOG_VOICE_PATHS, CATALOG_DATA_STORES_COMMIT),
                            (inventory_paths, inventory_source)):
        if not paths:
            continue
        ancestor = subprocess.run(
            ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', reviewed, source],
            capture_output=True).returncode == 0
        legacy.require(ancestor and all(
            legacy.entry(ROOT, source, name) == legacy.entry(ROOT, reviewed, name)
            for name in paths), 'v2_fixture_unreviewed_voice_source')
        if reviewed == MULTI_OWNER_INVENTORY_SOURCE:
            legacy.require(all(legacy.entry(ROOT, reviewed, name) == expected
                               for name, expected in MULTI_OWNER_INVENTORY_ENTRIES.items()),
                           'v2_fixture_unreviewed_voice_source')
    return added


def historical_jwks_fixture_entry(source, record):
    rows = [row for row in record['projection'] if row['path'] == JWKS_FIXTURE_PATH]
    legacy.require(len(rows) == 1 and rows[0]['after'] == JWKS_HISTORICAL_ENTRY
                   and legacy.entry(ROOT, record['source'], JWKS_FIXTURE_PATH)
                   == JWKS_HISTORICAL_ENTRY, 'v2_fixture_unreviewed_jwks_projection')
    actual = legacy.entry(ROOT, source, JWKS_FIXTURE_PATH)
    if actual == JWKS_HISTORICAL_ENTRY:
        reviewed = record['source']
    else:
        legacy.require(actual == JWKS_CURRENT_ENTRY
                       and legacy.entry(ROOT, JWKS_FIXTURE_SOURCE, JWKS_FIXTURE_PATH)
                       == JWKS_CURRENT_ENTRY, 'v2_fixture_unreviewed_jwks_source')
        reviewed = JWKS_FIXTURE_SOURCE
    ancestor = subprocess.run(
        ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor', reviewed, source],
        capture_output=True).returncode == 0
    legacy.require(ancestor, 'v2_fixture_unreviewed_jwks_source')
    return JWKS_HISTORICAL_ENTRY


class ReviewedJWKSFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = successor.load_record(ROOT)

    def test_reviewed_current_and_historical_entries_are_exact(self):
        for source in (git('rev-parse', 'HEAD'), JWKS_FIXTURE_SOURCE, self.record['source']):
            with self.subTest(source=source):
                self.assertEqual(historical_jwks_fixture_entry(source, self.record),
                                 JWKS_HISTORICAL_ENTRY)

    def test_unknown_content_mode_missing_path_and_disconnected_sources_are_rejected(self):
        current = git('rev-parse', 'HEAD')
        for variant in ('content', 'mode', 'missing', 'ancestry', 'historical_ancestry'):
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', current, env=env)
                if variant == 'missing':
                    git('update-index', '--force-remove', '--', JWKS_FIXTURE_PATH, env=env)
                elif variant != 'ancestry':
                    entry = JWKS_HISTORICAL_ENTRY if variant == 'historical_ancestry' else JWKS_CURRENT_ENTRY
                    mode = '100755' if variant == 'mode' else entry['mode']
                    oid = git('hash-object', '-w', '--stdin', data=b'unknown JWKS fixture\n') \
                        if variant == 'content' else entry['oid']
                    git('update-index', '--cacheinfo', mode + ',' + oid + ',' + JWKS_FIXTURE_PATH,
                        env=env)
                changed = RealGitSuccessorTest.commit(git('write-tree', env=env),
                    [BASE if variant in ('ancestry', 'historical_ancestry') else current])
            with self.subTest(variant=variant), self.assertRaisesRegex(
                    legacy.Rejected, '^v2_fixture_unreviewed_jwks_source$'):
                historical_jwks_fixture_entry(changed, self.record)


class C2ReviewedStoresSourceTest(unittest.TestCase):
    def test_v5_voice_additions_come_from_complete_reviewed_source(self):
        with tempfile.TemporaryDirectory() as directory:
            repo=Path(directory);prefix='src/backend/voice/'
            def g(*args, data=None):
                return subprocess.check_output(['git','-C',str(repo),*args],input=data).decode().strip()
            g('init','-q');g('config','user.name','fixture');g('config','user.email','fixture@example.invalid')
            old=prefix+'old.go';(repo/old).parent.mkdir(parents=True);(repo/old).write_text('old\n')
            g('add','.');g('commit','-qm','old unit');base=g('rev-parse','HEAD')
            names=[prefix+'new'+str(i)+'.go' for i in range(9)]
            for name in names:(repo/name).write_text(name+'\n')
            g('add','.');g('commit','-qm','reviewed source');h=g('rev-parse','HEAD')
            native=dict(version='NATIVE-P3-SOURCE-v5',source=h,projection=[])
            release=SimpleNamespace(FOUNDATION_BASE=h,NATIVE_VERSION='NATIVE-P3-SOURCE-v5',
                applicable=lambda r,s:subprocess.run(['git','-C',str(r),'merge-base','--is-ancestor',h,s],capture_output=True).returncode==0,
                production_record=lambda r:dict(source=h),load_native=lambda r:native)
            with patch(__name__+'.ROOT',repo),patch.dict(sys.modules,{'f13_release_source':release}):
                self.assertEqual(reviewed_catalog_voice_additions(h,dict(source=base)),set(names))
                for kind in ('unknown','deleted','content','mode','type','disconnected'):
                    index=repo/('voice-index-'+kind);env=dict(os.environ,GIT_INDEX_FILE=str(index))
                    subprocess.check_call(['git','-C',str(repo),'read-tree',h],env=env)
                    if kind=='deleted':
                        subprocess.check_call(['git','-C',str(repo),'update-index','--force-remove','--',old],env=env)
                    elif kind=='unknown':
                        oid=g('hash-object','-w','--stdin',data=b'unknown\n')
                        subprocess.check_call(['git','-C',str(repo),'update-index','--add','--cacheinfo','100644,'+oid+','+prefix+'unknown.go'],env=env)
                    elif kind in ('content','mode','type'):
                        oid=legacy.entry(repo,h,names[0])['oid'] if kind!='content' else g('hash-object','-w','--stdin',data=b'changed\n')
                        mode='100755' if kind=='mode' else '120000' if kind=='type' else '100644'
                        subprocess.check_call(['git','-C',str(repo),'update-index','--cacheinfo',mode+','+oid+','+names[0]],env=env)
                    tree=subprocess.check_output(['git','-C',str(repo),'write-tree'],env=env).decode().strip()
                    child=g('commit-tree',tree,*([] if kind=='disconnected' else ['-p',h]),'-m','fixture')
                    with self.subTest(kind=kind),self.assertRaises(legacy.Rejected):
                        reviewed_catalog_voice_additions(child,dict(source=base))
                for invalid in (dict(native,version='NATIVE-P3-SOURCE-v4'),dict(native,source='0'*40)):
                    with patch.object(release,'load_native',return_value=invalid),self.assertRaises(legacy.Rejected):
                        reviewed_catalog_voice_additions(h,dict(source=base))
                with patch.object(release,'production_record',side_effect=legacy.Rejected('unreviewed')):
                    with self.assertRaisesRegex(legacy.Rejected,'unreviewed'):
                        reviewed_catalog_voice_additions(h,dict(source=base))

    def test_v5_reviewed_fixture_requires_checked_exact_projection_and_ancestry(self):
        # Only qualification is a test seam; entries and ancestry are real Git.
        with tempfile.TemporaryDirectory() as directory:
            repo=Path(directory)
            def g(*args, data=None):
                return subprocess.check_output(['git','-C',str(repo),*args],input=data).decode().strip()
            g('init','-q');g('config','user.name','fixture');g('config','user.email','fixture@example.invalid')
            stores='docs/DATA_STORES.md';(repo/'docs').mkdir();(repo/stores).write_text('reviewed\n')
            g('add','.');g('commit','-qm','reviewed source');h=g('rev-parse','HEAD')
            entry=legacy.entry(repo,h,stores)
            record=dict(version='NATIVE-P3-SOURCE-v5',source=h,projection=[dict(path=stores,after=entry)])
            release=SimpleNamespace(FOUNDATION_BASE=h,NATIVE_VERSION='NATIVE-P3-SOURCE-v5',applicable=lambda r,s: subprocess.run(
                ['git','-C',str(r),'merge-base','--is-ancestor',h,s],capture_output=True).returncode==0,
                production_record=lambda r:dict(source=h),load_native=lambda r:record)
            with patch(__name__+'.ROOT',repo),patch.dict(sys.modules,{'f13_release_source':release}):
                self.assertTrue(reviewed_stores_source(h))
                for kind in ('content','mode','type','missing','disconnected'):
                    index=repo/('index-'+kind);env=dict(os.environ,GIT_INDEX_FILE=str(index))
                    subprocess.check_call(['git','-C',str(repo),'read-tree',h],env=env)
                    if kind=='missing':
                        subprocess.check_call(['git','-C',str(repo),'update-index','--force-remove','--',stores],env=env)
                    elif kind in ('content','mode','type'):
                        oid=entry['oid'] if kind in ('mode','type') else g('hash-object','-w','--stdin',data=b'unreviewed\n')
                        subprocess.check_call(['git','-C',str(repo),'update-index','--cacheinfo',
                            ('100755' if kind=='mode' else '120000' if kind=='type' else '100644')+','+oid+','+stores],env=env)
                    tree=subprocess.check_output(['git','-C',str(repo),'write-tree'],env=env).decode().strip()
                    parent=[] if kind=='disconnected' else ['-p',h]
                    child=g('commit-tree',tree,*parent,'-m','fixture')
                    with self.subTest(kind=kind):self.assertFalse(reviewed_stores_source(child))
                for invalid in (dict(record,projection=[]),dict(record,projection=record['projection']*2),
                                dict(record,source='0'*40),dict(record,version='NATIVE-P3-SOURCE-v4')):
                    with patch.object(release,'load_native',return_value=invalid),self.assertRaises(legacy.Rejected):
                        reviewed_stores_source(h)
                with patch.object(release,'production_record',side_effect=legacy.Rejected('unreviewed')):
                    with self.assertRaisesRegex(legacy.Rejected,'unreviewed'):reviewed_stores_source(h)

    def test_public_fixture_requires_specific_current_authority_failure(self):
        fixture=RealGitSuccessorTest('test_public_current_authority_rejects_historical_fixture')
        fixture.source='fixture-source';fixture.target='fixture-target'
        for v5,reason in ((True,'release_actual_head'),(False,'context_bootstrap_actual_head')):
            release=SimpleNamespace(applicable=lambda repo,target:v5)
            with self.subTest(v5=v5),patch(__name__+'.release_source_module',return_value=release),patch(__name__+'.current_source_module',return_value=None):
                with patch.object(authority,'qualify',side_effect=legacy.Rejected(reason)):
                    fixture.test_public_current_authority_rejects_historical_fixture()
                with patch.object(authority,'qualify',side_effect=legacy.Rejected('unrelated_error')):
                    with self.assertRaises(AssertionError):
                        fixture.test_public_current_authority_rejects_historical_fixture()

    def test_reviewed_audio_source_and_descendant_are_exact(self):
        source = '1c3c9630b2f61e22c6e8579290b3443f0425eaa1'
        expected = {'mode': '100644', 'type': 'blob',
                    'oid': 'af464029d432a499f58db19b6fa440fb5c0c0d7c'}
        with self.subTest(source=source):
            self.assertEqual(legacy.entry(ROOT, source, 'docs/DATA_STORES.md'), expected)
            self.assertTrue(reviewed_stores_source(source))
        current = git('rev-parse', 'HEAD')
        with self.subTest(source=current):
            self.assertEqual(legacy.entry(ROOT, current, 'docs/DATA_STORES.md'),
                             CURSORS_DATA_STORES_ENTRY)
            self.assertTrue(reviewed_stores_source(current))

    def test_reviewed_cursors_source_and_descendant_are_exact(self):
        for current in (CURSORS_DATA_STORES_COMMIT, git('rev-parse', 'HEAD')):
            with self.subTest(source=current):
                self.assertEqual(legacy.entry(ROOT, current, 'docs/DATA_STORES.md'),
                                 CURSORS_DATA_STORES_ENTRY)
                self.assertTrue(reviewed_stores_source(current))

    def test_inventory_tuple_and_unknown_content_mode_missing_and_ancestry(self):
        stores = 'docs/DATA_STORES.md'
        current = INVENTORY_DATA_STORES_COMMIT
        self.assertEqual(legacy.entry(ROOT, current, stores), INVENTORY_DATA_STORES_ENTRY)
        self.assertTrue(reviewed_stores_source(current))
        for variant in ('content', 'mode', 'missing', 'ancestry'):
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', current, env=env)
                if variant == 'missing':
                    git('update-index', '--force-remove', '--', stores, env=env)
                elif variant != 'ancestry':
                    mode = '100755' if variant == 'mode' else '100644'
                    oid = INVENTORY_DATA_STORES_ENTRY['oid'] if variant == 'mode' else git(
                        'hash-object', '-w', '--stdin', data=b'unreviewed inventory fixture\n')
                    git('update-index', '--cacheinfo', mode + ',' + oid + ',' + stores, env=env)
                changed = RealGitSuccessorTest.commit(
                    git('write-tree', env=env), [BASE if variant == 'ancestry' else current])
            with self.subTest(variant=variant):
                self.assertFalse(reviewed_stores_source(changed))

    def test_exact_reviewed_c2_tuple_and_existing_sources(self):
        reviewed = '91ec85e27774d5110a16b2082c10ae1cd970822e'
        expected = {'mode': '100644', 'type': 'blob',
                    'oid': '1896bde4e985be99d353d76d1f778e9dbf019c3d'}
        self.assertEqual(legacy.entry(ROOT, reviewed, 'docs/DATA_STORES.md'), expected)
        for source in (reviewed, git('rev-parse', 'HEAD'),
                       DATA_STORES_COMMIT, CATALOG_DATA_STORES_COMMIT):
            with self.subTest(source=source):
                self.assertTrue(reviewed_stores_source(source))

    def test_c2_tuple_rejects_unknown_bytes_mode_and_disconnected_ancestry(self):
        current = C2_DATA_STORES_COMMIT
        stores = 'docs/DATA_STORES.md'
        for variant in ('content', 'mode', 'ancestry'):
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', current, env=env)
                entry = legacy.entry(ROOT, current, stores)
                if variant != 'ancestry':
                    mode = '100755' if variant == 'mode' else entry['mode']
                    oid = entry['oid'] if variant == 'mode' else git(
                        'hash-object', '-w', '--stdin', data=b'unknown C2 stores fixture\n')
                    git('update-index', '--cacheinfo', mode + ',' + oid + ',' + stores, env=env)
                changed = RealGitSuccessorTest.commit(
                    git('write-tree', env=env), [BASE if variant == 'ancestry' else current])
            with self.subTest(variant=variant):
                self.assertFalse(reviewed_stores_source(changed))


class ReviewedColdStartDocumentTest(unittest.TestCase):
    def test_reviewed_community_role_source_and_descendant_are_exact(self):
        source = '8c6557ae11ee53212c082d3708263e701c20e974'
        expected = {'mode': '100644', 'type': 'blob',
                    'oid': '43217ef76502773259ab12f64baf5c097c8fb84a'}
        document = 'docs/microservices/space-service.md'
        # The historical source stays byte-exact; descendants are accepted by
        # the reviewed-tuple loop (the document legitimately advanced past the
        # community-role state with the merged PR #1249 lease documentation).
        self.assertEqual(legacy.entry(ROOT, source, document), expected)
        for current in (source, git('rev-parse', 'HEAD')):
            with self.subTest(source=current):
                self.assertTrue(reviewed_cold_start_document(current))

    def test_exact_reviewed_source_and_descendant(self):
        source = '9bb0f3306e04e15fffcd899df21dd4094fa11b0c'
        expected = {'mode': '100644', 'type': 'blob',
                    'oid': 'c188c69aadd32f189ed80cf3ab9682f589442a24'}
        document = 'docs/microservices/space-service.md'
        self.assertEqual(legacy.entry(ROOT, source, document), expected)
        for current in (source, git('rev-parse', 'HEAD')):
            with self.subTest(source=current):
                self.assertTrue(reviewed_cold_start_document(current))

    def test_unknown_bytes_mode_missing_path_and_disconnected_ancestry_reject(self):
        current = git('rev-parse', 'HEAD')
        document = 'docs/microservices/space-service.md'
        for variant in ('content', 'mode', 'missing', 'ancestry'):
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', current, env=env)
                entry = legacy.entry(ROOT, current, document)
                if variant == 'missing':
                    git('update-index', '--force-remove', '--', document, env=env)
                elif variant != 'ancestry':
                    mode = '100755' if variant == 'mode' else entry['mode']
                    oid = entry['oid'] if variant == 'mode' else git(
                        'hash-object', '-w', '--stdin', data=b'unreviewed cold-start document\n')
                    git('update-index', '--cacheinfo', mode + ',' + oid + ',' + document, env=env)
                changed = RealGitSuccessorTest.commit(
                    git('write-tree', env=env), [BASE if variant == 'ancestry' else current])
            with self.subTest(variant=variant):
                self.assertFalse(reviewed_cold_start_document(changed))


class ReviewedCurrentDocumentSourcesTest(unittest.TestCase):
    def test_each_new_tuple_rejects_content_mode_missing_and_disconnected_ancestry(self):
        for name, current, check in (
                ('docs/DATA_STORES.md', '1c3c9630b2f61e22c6e8579290b3443f0425eaa1',
                 reviewed_stores_source),
                ('docs/DATA_STORES.md', CURSORS_DATA_STORES_COMMIT,
                 reviewed_stores_source),
                ('docs/microservices/space-service.md', '8c6557ae11ee53212c082d3708263e701c20e974',
                 reviewed_cold_start_document),
                ('docs/microservices/space-service.md', BAN_LEASE_DOCUMENT_COMMIT,
                 reviewed_cold_start_document)):
            for variant in ('content', 'mode', 'missing', 'ancestry'):
                with tempfile.TemporaryDirectory() as directory:
                    env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                    git('read-tree', current, env=env)
                    entry = legacy.entry(ROOT, current, name)
                    if variant == 'missing':
                        git('update-index', '--force-remove', '--', name, env=env)
                    elif variant != 'ancestry':
                        mode = '100755' if variant == 'mode' else entry['mode']
                        oid = entry['oid'] if variant == 'mode' else git(
                            'hash-object', '-w', '--stdin', data=b'unreviewed document source\n')
                        git('update-index', '--cacheinfo', mode + ',' + oid + ',' + name, env=env)
                    source = RealGitSuccessorTest.commit(git('write-tree', env=env),
                        [BASE if variant == 'ancestry' else current])
                with self.subTest(path=name, variant=variant):
                    self.assertFalse(check(source))


class ReviewedUserCustodyVoiceSourceTest(unittest.TestCase):
    def test_exact_generated_custody_additions_and_descendant(self):
        record = successor.load_record(ROOT)
        source = 'e97c16b56d19c94e03f5a4735df23dd5b0c7bd25'
        prefix = 'src/backend/voice/'
        before = {p for p in legacy.tree(str(ROOT), record['source']) if p.startswith(prefix)}
        baseline = {p for p in legacy.tree(str(ROOT), 'a8ce5dcfbef972ca4faa1bb909fe2fdf86f9f259') if p.startswith(prefix)}
        custody = {
            'src/backend/voice/pb/voice/user/v1/user_source_custody.pb.go',
            'src/backend/voice/pb/voice/user/v1/user_source_custody_grpc.pb.go',
        }
        self.assertEqual(reviewed_catalog_voice_additions(
            'a8ce5dcfbef972ca4faa1bb909fe2fdf86f9f259', record), baseline - before)
        for current in (source, git('rev-parse', 'HEAD')):
            with self.subTest(source=current):
                auth_ancestor = subprocess.run(
                    ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
                     AUTH_PROFILE_VOICE_SOURCE, current], capture_output=True).returncode == 0
                self.assertEqual(reviewed_catalog_voice_additions(current, record),
                                 (baseline - before) | custody |
                                 (set(AUTH_PROFILE_VOICE_ENTRIES) if auth_ancestor else set()))

    def test_custody_source_rejects_mutation_mode_removal_extra_and_disconnected_history(self):
        record = successor.load_record(ROOT)
        current = 'e97c16b56d19c94e03f5a4735df23dd5b0c7bd25'
        custody = (
            'src/backend/voice/pb/voice/user/v1/user_source_custody.pb.go',
            'src/backend/voice/pb/voice/user/v1/user_source_custody_grpc.pb.go',
        )
        for name in custody:
            for variant in ('content', 'mode', 'symlink', 'other_blob', 'missing', 'ancestry', 'extra'):
                with tempfile.TemporaryDirectory() as directory:
                    env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                    git('read-tree', current, env=env)
                    entry = legacy.entry(ROOT, current, name)
                    if variant == 'missing':
                        git('update-index', '--force-remove', '--', name, env=env)
                    elif variant == 'extra':
                        extra = 'src/backend/voice/pb/voice/user/v1/unreviewed_extra.pb.go'
                        git('update-index', '--add', '--cacheinfo', '100644,' + entry['oid'] + ',' + extra, env=env)
                    elif variant != 'ancestry':
                        mode = ('100755' if variant == 'mode' else
                                '120000' if variant == 'symlink' else entry['mode'])
                        oid = (entry['oid'] if variant in ('mode', 'symlink') else
                               legacy.entry(ROOT, current, custody[1] if name == custody[0] else custody[0])['oid']
                               if variant == 'other_blob' else git(
                                   'hash-object', '-w', '--stdin', data=b'unreviewed custody source\n'))
                        git('update-index', '--cacheinfo', mode + ',' + oid + ',' + name, env=env)
                    changed = RealGitSuccessorTest.commit(git('write-tree', env=env),
                                                          [BASE if variant == 'ancestry' else current])
                with self.subTest(path=name, variant=variant), self.assertRaisesRegex(
                        legacy.Rejected, '^v2_fixture_unreviewed_voice_source$'):
                    reviewed_catalog_voice_additions(changed, record)


class ReviewedMultiOwnerInventorySourceTest(unittest.TestCase):
    def test_complete_reviewed_inventory_source_and_descendant(self):
        record = successor.load_record(ROOT)
        source = '1cc1d46023bd31c473136fa285446ba30e9ef99a'
        paths = INVENTORY_VOICE_PATHS | {
            'src/backend/voice/pb/voice/messaging/v1/reference_inventory.pb.go',
            'src/backend/voice/pb/voice/messaging/v1/reference_inventory_grpc.pb.go'}
        for current in (source, git('rev-parse', 'HEAD')):
            with self.subTest(source=current):
                custody_ancestor = subprocess.run(
                    ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
                     USER_CUSTODY_VOICE_SOURCE, current], capture_output=True).returncode == 0
                auth_ancestor = subprocess.run(
                    ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
                     AUTH_PROFILE_VOICE_SOURCE, current], capture_output=True).returncode == 0
                self.assertEqual(reviewed_catalog_voice_additions(current, record),
                                 CATALOG_VOICE_PATHS | paths |
                                 (set(USER_CUSTODY_VOICE_ENTRIES) if custody_ancestor else set()) |
                                 (set(AUTH_PROFILE_VOICE_ENTRIES) if auth_ancestor else set()))

    def test_mixed_old_and_new_inventory_closure_rejects(self):
        record = successor.load_record(ROOT)
        name = 'src/backend/voice/pb/voice/common/v1/reference_inventory.pb.go'
        old = legacy.entry(ROOT, INVENTORY_DATA_STORES_COMMIT, name)
        self.assertNotEqual(old, MULTI_OWNER_INVENTORY_ENTRIES[name])
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
            git('read-tree', MULTI_OWNER_INVENTORY_SOURCE, env=env)
            git('update-index', '--cacheinfo', old['mode'] + ',' + old['oid'] + ',' + name, env=env)
            source = RealGitSuccessorTest.commit(git('write-tree', env=env),
                                                 [MULTI_OWNER_INVENTORY_SOURCE])
        with self.assertRaisesRegex(legacy.Rejected, '^v2_fixture_unreviewed_voice_source$'):
            reviewed_catalog_voice_additions(source, record)

    def test_complete_inventory_rejects_each_changed_mode_content_missing_and_disconnected_source(self):
        record = successor.load_record(ROOT)
        current = '1cc1d46023bd31c473136fa285446ba30e9ef99a'
        paths = INVENTORY_VOICE_PATHS | {
            'src/backend/voice/pb/voice/messaging/v1/reference_inventory.pb.go',
            'src/backend/voice/pb/voice/messaging/v1/reference_inventory_grpc.pb.go'}
        for name in sorted(paths):
            for variant in ('content', 'mode', 'missing', 'ancestry'):
                with tempfile.TemporaryDirectory() as directory:
                    env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                    git('read-tree', current, env=env)
                    entry = legacy.entry(ROOT, current, name)
                    if variant == 'missing':
                        git('update-index', '--force-remove', '--', name, env=env)
                    elif variant != 'ancestry':
                        mode = '100755' if variant == 'mode' else entry['mode']
                        oid = entry['oid'] if variant == 'mode' else git(
                            'hash-object', '-w', '--stdin', data=b'unreviewed inventory source\n')
                        git('update-index', '--cacheinfo', mode + ',' + oid + ',' + name, env=env)
                    source = RealGitSuccessorTest.commit(git('write-tree', env=env),
                        [BASE if variant == 'ancestry' else current])
                with self.subTest(path=name, variant=variant), self.assertRaisesRegex(
                        legacy.Rejected, '^v2_fixture_unreviewed_voice_source$'):
                    reviewed_catalog_voice_additions(source, record)


class RealGitSuccessorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = git('rev-parse', 'HEAD')
        cls.record = successor.load_record(ROOT)
        # This suite preserves the v2 unit's unchanged predicates after a
        # separately reviewed v3 documentation source exists. Restore only the
        # exact v2 document in a private Git tree; never alter the checkout or
        # treat the resulting fixture as current production source authority.
        document = 'docs/microservices/space-service.md'
        expected = next(row['after'] for row in cls.record['projection'] if row['path'] == document)
        if legacy.entry(ROOT, cls.source, document) != expected:
            legacy.require(authority.documentation is not None, 'v2_fixture_unknown_document_source')
            current = authority.documentation.load_record(ROOT)
            reviewed = next(row['after'] for row in current['projection'] if row['path'] == document)
            actual = legacy.entry(ROOT, cls.source, document)
            catalog = legacy.entry(ROOT, CATALOG_DOCUMENT_COMMIT, document)
            catalog_ancestor = subprocess.run(
                ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
                 CATALOG_DOCUMENT_COMMIT, cls.source], capture_output=True).returncode == 0
            legacy.require(actual == reviewed or (catalog_ancestor and actual == catalog)
                           or reviewed_cold_start_document(cls.source),
                           'v2_fixture_unreviewed_document_source')
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', cls.source, env=env)
                git('update-index', '--add', '--cacheinfo',
                    expected['mode'] + ',' + expected['oid'] + ',' + document, env=env)
                cls.source = cls.commit(git('write-tree', env=env), [cls.source])
        stores = 'docs/DATA_STORES.md'
        stores_expected = next(row['after'] for row in cls.record['projection'] if row['path'] == stores)
        if legacy.entry(ROOT, cls.source, stores) != stores_expected:
            legacy.require(reviewed_stores_source(cls.source),
                           'v2_fixture_unreviewed_stores_source')
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', cls.source, env=env)
                git('update-index', '--add', '--cacheinfo',
                    stores_expected['mode'] + ',' + stores_expected['oid'] + ',' + stores, env=env)
                cls.source = cls.commit(git('write-tree', env=env), [cls.source])
        jwks_expected = historical_jwks_fixture_entry(cls.source, cls.record)
        if legacy.entry(ROOT, cls.source, JWKS_FIXTURE_PATH) != jwks_expected:
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', cls.source, env=env)
                git('update-index', '--cacheinfo', jwks_expected['mode'] + ','
                    + jwks_expected['oid'] + ',' + JWKS_FIXTURE_PATH, env=env)
                cls.source = cls.commit(git('write-tree', env=env), [cls.source])
        additions = reviewed_catalog_voice_additions(cls.source, cls.record)
        if additions:
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', cls.source, env=env)
                git('update-index', '--force-remove', '--', *sorted(additions), env=env)
                cls.source = cls.commit(git('write-tree', env=env), [cls.source])
        # Current generated dependencies can advance independently of v2. Pin
        # every historical context entry in this private fixture, including its
        # mode; never relax the verifier or use current bytes as v2 authority.
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
            git('read-tree', cls.source, env=env)
            entries = ''.join(row['entry']['mode'] + ' ' + row['entry']['oid']
                              + '\t' + row['path'] + '\n' for row in cls.record['context'])
            git('update-index', '--index-info', data=entries.encode(), env=env)
            cls.source = cls.commit(git('write-tree', env=env), [cls.source])
        cls.context_path = next(row['path'] for row in cls.record['context']
                                if row['path'].startswith('src/backend/voice/internal/store/')
                                and row['path'].endswith('.go'))
        cls.target = cls.commit(git('rev-parse', cls.source + '^{tree}'), [BASE, cls.source])

    @staticmethod
    def commit(tree, parents):
        args = ['commit-tree', tree]
        for parent in parents:
            args += ['-p', parent]
        env=dict(os.environ,GIT_AUTHOR_NAME='F13 fixture',GIT_COMMITTER_NAME='F13 fixture',
                 GIT_AUTHOR_EMAIL='fixture@example.invalid',GIT_COMMITTER_EMAIL='fixture@example.invalid')
        return git(*args, data=b'Synthetic successor validation fixture; no admission\n',env=env)

    def qualify(self, source=None, target=None):
        source, target = source or self.source, target or self.target
        return successor.qualify(ROOT, BASE, source, target, 'pull_request',
                                 'refs/pull/875/merge', target, '', 'master')

    def test_public_current_authority_rejects_historical_fixture(self):
        current=current_source_module()
        release=release_source_module()
        if current is not None and current.applicable(ROOT,self.target):
            reason='current_actual_head'
        elif release is not None and release.applicable(ROOT,self.target):
            reason='release_actual_head'
        else:
            reason='context_bootstrap_actual_head'
        with self.assertRaisesRegex(legacy.Rejected, '^'+reason+'$'):
            authority.qualify(ROOT, BASE, self.source, self.target, 'pull_request',
                              'refs/pull/875/merge', self.target, '', 'master')

    def changed(self, name, content=b'changed fixture input\n', mode='100644'):
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory)/'index'))
            git('read-tree', self.source, env=env)
            blob = git('hash-object', '-w', '--stdin', data=content)
            git('update-index', '--add', '--cacheinfo', mode + ',' + blob + ',' + name, env=env)
            source = self.commit(git('write-tree', env=env), [self.source])
        return source, self.commit(git('rev-parse', source+'^{tree}'), [BASE, source])

    def test_exact_whole_unit_and_event(self):
        binding = self.qualify()
        self.assertEqual(binding['version'], successor.VERSION)
        self.assertEqual(len(binding['paths']), 99)
        verifier, record = authority.verified_record(ROOT, binding)
        self.assertIs(verifier, successor)
        self.assertEqual(record, self.record)

    def test_jwks_projection_restores_only_private_tree_and_preserves_checkout(self):
        current = git('rev-parse', 'HEAD')
        self.assertEqual(legacy.entry(ROOT, self.source, JWKS_FIXTURE_PATH), JWKS_HISTORICAL_ENTRY)
        self.assertEqual(legacy.entry(ROOT, current, JWKS_FIXTURE_PATH), JWKS_CURRENT_ENTRY)
        self.assertEqual((ROOT / JWKS_FIXTURE_PATH).read_bytes(),
                         legacy.git(ROOT, 'show', current + ':' + JWKS_FIXTURE_PATH))

    def test_historical_fixture_has_complete_pinned_context(self):
        for row in self.record['context']:
            with self.subTest(path=row['path']):
                self.assertEqual(legacy.entry(ROOT, self.source, row['path']), row['entry'])

    def test_stores_fixture_restores_exact_historical_projection(self):
        stores = 'docs/DATA_STORES.md'
        expected = next(row['after'] for row in self.record['projection'] if row['path'] == stores)
        self.assertEqual(legacy.entry(ROOT, self.source, stores), expected)
        self.assertNotEqual(legacy.entry(ROOT, git('rev-parse', 'HEAD'), stores), expected)

    def test_document_restoration_is_private_and_preserves_checkout(self):
        document = 'docs/microservices/space-service.md'
        current = git('rev-parse', 'HEAD')
        expected = next(row['after'] for row in self.record['projection']
                        if row['path'] == document)
        self.assertEqual(legacy.entry(ROOT, self.source, document), expected)
        self.assertNotEqual(legacy.entry(ROOT, current, document), expected)
        self.assertEqual((ROOT / document).read_bytes(),
                         legacy.git(ROOT, 'show', current + ':' + document))

    def test_stores_source_guard_accepts_only_exact_reviewed_entries(self):
        self.assertTrue(reviewed_stores_source(git('rev-parse', 'HEAD')))
        for reviewed in (DATA_STORES_COMMIT, CATALOG_DATA_STORES_COMMIT,
                         D1_DATA_STORES_COMMIT, C2_DATA_STORES_COMMIT,
                         D1_C2_DATA_STORES_COMMIT, CURSORS_DATA_STORES_COMMIT):
            with self.subTest(source=reviewed):
                self.assertTrue(reviewed_stores_source(reviewed))
        stores = 'docs/DATA_STORES.md'
        raw = (ROOT / stores).read_bytes()
        for content, mode in ((raw + b'\nunreviewed fixture change\n', '100644'),
                              (raw, '100755')):
            source, _ = self.changed(stores, content, mode)
            with self.subTest(mode=mode):
                self.assertFalse(reviewed_stores_source(source))

    def test_d1_stores_source_matches_reviewed_full_entry(self):
        self.assertEqual(legacy.entry(ROOT, D1_DATA_STORES_COMMIT,
                                      'docs/DATA_STORES.md'), D1_DATA_STORES_ENTRY)
        self.assertTrue(reviewed_stores_source(D1_DATA_STORES_COMMIT))

    def test_d1_c2_union_and_current_inventory_entries_are_exact(self):
        self.assertEqual(legacy.entry(ROOT, D1_C2_DATA_STORES_COMMIT,
                                      'docs/DATA_STORES.md'), D1_C2_DATA_STORES_ENTRY)
        current=git('rev-parse','HEAD')
        verified=reviewed_v5_source(current)
        entry=legacy.entry(ROOT,current,'docs/DATA_STORES.md')
        if verified is not None:
            expected=reviewed_v5_stores_entry(*verified)
            # The reviewed cursors DATA_STORES.md documentation (PR #1124) extends
            # the reviewed stores chain past the v5 foundation source. Admit only
            # the exact pinned entry and its reviewed ancestry, never later content.
            if entry == CURSORS_DATA_STORES_ENTRY and legacy.entry(
                    ROOT,CURSORS_DATA_STORES_COMMIT,'docs/DATA_STORES.md') == CURSORS_DATA_STORES_ENTRY and subprocess.run(
                    ['git','-C',str(ROOT),'merge-base','--is-ancestor',
                     CURSORS_DATA_STORES_COMMIT,current],capture_output=True).returncode == 0:
                expected=CURSORS_DATA_STORES_ENTRY
        elif entry == CURSORS_DATA_STORES_ENTRY and legacy.entry(
                ROOT,CURSORS_DATA_STORES_COMMIT,'docs/DATA_STORES.md') == CURSORS_DATA_STORES_ENTRY and subprocess.run(
                ['git','-C',str(ROOT),'merge-base','--is-ancestor',
                 CURSORS_DATA_STORES_COMMIT,current],capture_output=True).returncode == 0:
            expected=CURSORS_DATA_STORES_ENTRY
        else:
            expected=AUDIO_DATA_STORES_ENTRY
        self.assertEqual(entry,expected)
        self.assertTrue(reviewed_stores_source(D1_C2_DATA_STORES_COMMIT))
        self.assertTrue(reviewed_stores_source(git('rev-parse', 'HEAD')))

    def test_d1_c2_union_rejects_unknown_bytes_mode_missing_and_disconnected_source(self):
        current = git('rev-parse', 'HEAD')
        stores = 'docs/DATA_STORES.md'
        for variant in ('content', 'mode', 'missing', 'ancestry'):
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', current, env=env)
                if variant == 'missing':
                    git('update-index', '--force-remove', '--', stores, env=env)
                elif variant != 'ancestry':
                    entry = D1_C2_DATA_STORES_ENTRY
                    mode = '100755' if variant == 'mode' else entry['mode']
                    oid = entry['oid'] if variant == 'mode' else git(
                        'hash-object', '-w', '--stdin', data=b'unknown D1/C2 union fixture\n')
                    git('update-index', '--cacheinfo', mode + ',' + oid + ',' + stores, env=env)
                changed = self.commit(git('write-tree', env=env),
                                      [BASE if variant == 'ancestry' else current])
            with self.subTest(variant=variant):
                self.assertFalse(reviewed_stores_source(changed))

    def test_stores_source_guard_rejects_matching_bytes_without_reviewed_ancestry(self):
        stores = 'docs/DATA_STORES.md'
        source, _ = self.changed(stores, (ROOT / stores).read_bytes())
        self.assertTrue(reviewed_stores_source(source))
        unrelated = self.commit(git('rev-parse', source + '^{tree}'), [BASE])
        self.assertEqual(legacy.entry(ROOT, unrelated, stores), legacy.entry(ROOT, source, stores))
        self.assertFalse(reviewed_stores_source(unrelated))

    def test_catalog_fixture_has_exact_historical_voice_inventory(self):
        prefix = 'src/backend/voice/'
        expected = {name for name in legacy.tree(str(ROOT), self.record['source']) if name.startswith(prefix)}
        actual = {name for name in legacy.tree(str(ROOT), self.source) if name.startswith(prefix)}
        self.assertEqual(actual, expected)
        current=git('rev-parse', 'HEAD')
        verified=reviewed_v5_source(current)
        reviewed_additions=({name for name in legacy.tree(str(ROOT),verified[0]) if name.startswith(prefix)}-expected
                            if verified is not None else CATALOG_VOICE_PATHS | MULTI_OWNER_INVENTORY_VOICE_PATHS)
        if verified is not None and subprocess.run(
                ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
                 USER_CUSTODY_VOICE_SOURCE, current], capture_output=True).returncode == 0:
            reviewed_additions |= set(USER_CUSTODY_VOICE_ENTRIES)
        if verified is not None and subprocess.run(
                ['git', '-C', str(ROOT), 'merge-base', '--is-ancestor',
                 AUTH_PROFILE_VOICE_SOURCE, current], capture_output=True).returncode == 0:
            reviewed_additions |= set(AUTH_PROFILE_VOICE_ENTRIES)
        self.assertEqual(reviewed_catalog_voice_additions(current,self.record),reviewed_additions)
        unknown, _ = self.changed('src/backend/voice/unreviewed-fixture.go')
        with self.assertRaisesRegex(legacy.Rejected, 'v2_fixture_unreviewed_voice_source'):
            reviewed_catalog_voice_additions(unknown, self.record)

    def test_catalog_source_guard_rejects_content_mode_missing_paths_and_unrelated_ancestry(self):
        current = git('rev-parse', 'HEAD')
        name = sorted(CATALOG_VOICE_PATHS)[0]
        for variant in ('content', 'mode', 'missing_catalog', 'missing_historical'):
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', current, env=env)
                if variant.startswith('missing_'):
                    removed = self.context_path if variant == 'missing_historical' else name
                    git('update-index', '--force-remove', '--', removed, env=env)
                else:
                    entry = legacy.entry(ROOT, current, name)
                    mode = '100755' if variant == 'mode' else entry['mode']
                    oid = entry['oid'] if variant == 'mode' else git(
                        'hash-object', '-w', '--stdin', data=b'unreviewed generated fixture\n')
                    git('update-index', '--cacheinfo', mode + ',' + oid + ',' + name, env=env)
                changed = self.commit(git('write-tree', env=env), [current])
            with self.subTest(variant=variant), self.assertRaisesRegex(
                    legacy.Rejected, 'v2_fixture_unreviewed_voice_source'):
                reviewed_catalog_voice_additions(changed, self.record)
        unrelated = self.commit(git('rev-parse', current + '^{tree}'), [BASE])
        with self.assertRaisesRegex(legacy.Rejected, 'v2_fixture_unreviewed_voice_source'):
            reviewed_catalog_voice_additions(unrelated, self.record)

    def test_inventory_source_guard_rejects_content_mode_and_missing_paths(self):
        current = git('rev-parse', 'HEAD')
        name = sorted(INVENTORY_VOICE_PATHS)[0]
        self.assertEqual(reviewed_catalog_voice_additions(self.record['source'], self.record), set())
        for variant in ('content', 'mode', 'missing_one', 'missing_all', 'missing_both_sets'):
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, GIT_INDEX_FILE=str(Path(directory) / 'index'))
                git('read-tree', current, env=env)
                if variant.startswith('missing_'):
                    removed = (sorted(INVENTORY_VOICE_PATHS | CATALOG_VOICE_PATHS)
                               if variant == 'missing_both_sets' else
                               sorted(INVENTORY_VOICE_PATHS) if variant == 'missing_all' else [name])
                    git('update-index', '--force-remove', '--', *removed, env=env)
                else:
                    entry = legacy.entry(ROOT, current, name)
                    mode = '100755' if variant == 'mode' else entry['mode']
                    oid = entry['oid'] if variant == 'mode' else git(
                        'hash-object', '-w', '--stdin', data=b'unreviewed inventory fixture\n')
                    git('update-index', '--cacheinfo', mode + ',' + oid + ',' + name, env=env)
                changed = self.commit(git('write-tree', env=env), [current])
            with self.subTest(variant=variant), self.assertRaisesRegex(
                    legacy.Rejected, 'v2_fixture_unreviewed_voice_source'):
                reviewed_catalog_voice_additions(changed, self.record)

    def test_projection_drift(self):
        with self.assertRaisesRegex(legacy.Rejected, 'projection_drift'):
            self.qualify(*self.changed('src/backend/voice/main.go'))

    def test_context_drift(self):
        with self.assertRaisesRegex(legacy.Rejected, 'context_drift'):
            self.qualify(*self.changed(self.context_path))

    def test_context_mode_drift(self):
        name=self.context_path
        with self.assertRaisesRegex(legacy.Rejected,'context_drift'):
            self.qualify(*self.changed(name,(ROOT/name).read_bytes(),'100755'))

    def test_dynamic_spec_outside_script_directory(self):
        code = '''import importlib.util,sys
spec=importlib.util.spec_from_file_location('extracted_native',sys.argv[1])
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
b=m.successor.qualify(*sys.argv[2:]);assert b['version']=='NATIVE-P3-SOURCE-v2'
'''
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable,'-c',code,str(ROOT/'scripts/ci/f13_native_p3_authority.py'),
                            str(ROOT),BASE,self.source,self.target,'pull_request','refs/pull/875/merge',
                            self.target,'','master'],cwd=directory,check=True,capture_output=True)

    def bridge(self, historical_mutation=None):
        spec=importlib.util.spec_from_file_location('successor_f54',ROOT/'scripts/ci/f13_f54_history.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        binding=self.qualify(); previous=legacy.load_record(ROOT)
        historical=dict(binding,version=previous['version'],snapshot=previous['source'],
                        record=legacy.PINNED_RECORD_COMMIT,record_sha256=legacy.PINNED_RECORD_SHA256,
                        paths=[r['path'] for r in previous['projection']])
        if historical_mutation: historical_mutation(historical)
        return module.current_author_J_native_applicability(ROOT,authority,historical,binding)

    def test_exact_predecessor_bridge(self):
        proof=self.bridge()
        self.assertEqual(proof['predecessor']['record'],legacy.PINNED_RECORD_COMMIT)
        self.assertEqual(proof['successor_lineage']['record'],legacy.PINNED_RECORD_COMMIT)
        self.assertFalse(proof['admission'])

    def test_historical_projection_tamper(self):
        with self.assertRaisesRegex(ValueError,'current_author_J_complete_historical_membership'):
            self.bridge(lambda b:b['paths'].pop())

    def test_historical_record_tamper(self):
        with self.assertRaisesRegex(ValueError,'current_author_J_historical_record_hash'):
            self.bridge(lambda b:b.update(record_sha256='0'*64))

    def test_new_voice_path(self):
        with self.assertRaisesRegex(legacy.Rejected, 'voice_tree_added_or_removed'):
            self.qualify(*self.changed('src/backend/voice/unreviewed.go'))

    def test_record_drift(self):
        with self.assertRaisesRegex(legacy.Rejected, 'successor_record_drift'):
            self.qualify(*self.changed(successor.RECORD_PATH))

    def test_evidence_drift(self):
        with self.assertRaisesRegex(legacy.Rejected, 'successor_evidence_drift'):
            self.qualify(*self.changed(self.record['evidence'][0]['name']))

    def test_old_verifier_immutable(self):
        with self.assertRaisesRegex(legacy.Rejected, 'successor_carrier_'):
            self.qualify(*self.changed(legacy.VERIFIER_PATH))

    def test_carrier_mode(self):
        with self.assertRaisesRegex(legacy.Rejected, 'successor_carrier_mode'):
            self.qualify(*self.changed(successor.VERIFIER_PATH,
                (ROOT/successor.VERIFIER_PATH).read_bytes(), '100755'))

    def test_record_cannot_be_its_own_carrier(self):
        source = successor.PINNED_RECORD_COMMIT
        target = self.commit(git('rev-parse',source+'^{tree}'),[BASE,source])
        with self.assertRaisesRegex(legacy.Rejected, 'missing_carrier'):
            self.qualify(source,target)

    def test_wrong_event_parent(self):
        target = self.commit(git('rev-parse',self.source+'^{tree}'),[self.source,BASE])
        with self.assertRaisesRegex(legacy.Rejected,'master_shape_or_before'):
            self.qualify(target=target)

    def test_result_drift(self):
        changed,_ = self.changed('outside-unit-fixture.txt')
        target = self.commit(git('rev-parse',changed+'^{tree}'),[BASE,self.source])
        with self.assertRaisesRegex(legacy.Rejected,'master_result'):
            self.qualify(target=target)

    def test_caller_version_cannot_select_authority(self):
        binding = self.qualify()
        binding['version'] = 'NATIVE-P3-SOURCE-v1'
        with self.assertRaisesRegex(legacy.Rejected,'native_unknown_authority_tuple'):
            authority.verified_record(ROOT,binding)

    def test_empty_map_cannot_claim_complete_authority(self):
        binding = self.qualify()
        with tempfile.TemporaryDirectory() as directory:
            map_path, history_path = Path(directory)/'map', Path(directory)/'history'
            map_path.write_bytes(b'');history_path.write_bytes(b'')
            with self.assertRaisesRegex(legacy.Rejected,'map_incomplete'):
                authority.audit_map(ROOT,binding,map_path,history_path)
            self.assertEqual(map_path.read_bytes(),b'')
            self.assertEqual(history_path.read_bytes(),b'')

    def test_prior_runtime_taint_cannot_be_cleared(self):
        binding=self.qualify(); name='docs/DATA_STORES.md'
        expected=legacy.entry(ROOT,self.record['source'],name)
        row=None
        for owner in git('log','--format=%H','--no-merges',self.record['source'],'--',name).splitlines():
            parents=git('rev-list','--parents','-n','1',owner).split()
            if len(parents)!=2 or legacy.entry(ROOT,owner,name)!=expected: continue
            parent=parents[1]
            delta=git('diff','--name-only',parent,owner).splitlines()
            if legacy.runtime_changed(delta): continue
            row='\t'.join([name,'false',owner,parent,parent,owner,parent,parent]); break
        self.assertIsNotNone(row,'fixture requires an actual nonruntime direct source edge')
        with tempfile.TemporaryDirectory() as directory:
            map_path,history_path=Path(directory)/'map',Path(directory)/'history'
            map_path.write_text(row+'\n')
            history_path.write_text(row.replace('\tfalse\t','\ttrue\t',1)+'\n'+row+'\n')
            with self.assertRaisesRegex(legacy.Rejected,'map_prior_runtime_taint'):
                authority.audit_map(ROOT,binding,map_path,history_path)


if __name__ == '__main__':
    unittest.main()
