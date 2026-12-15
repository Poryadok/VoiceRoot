import base64
import copy
import importlib.util
import json
import hashlib
import re
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock
import yaml
import nonnats_plan
import source_plan

SOURCE = Path(__file__).resolve().parents[3]
TAG = 'a' * 40

def release_fixture():
    # Synthetic offline data only; never an operator/candidate artifact.
    import release_policy_wiring as wiring
    policy = {'schema_version': 2, 'profile': 'free-invite-alpha', 'source_sha': TAG,
        'capabilities': {name: 'disabled' for name in wiring.CAPABILITIES},
        'rich_intents': {**{name: 'qualified' for name in wiring.BASELINE},
                         **{name: 'disabled' for name in wiring.RESTRICTED}}}
    raw = json.dumps(policy, sort_keys=True, separators=(',', ':')) + '\n'
    return {'profile': 'free-invite-alpha', 'source_sha': TAG,
        'policy_sha256': hashlib.sha256(raw.encode()).hexdigest(),
        'policy_object': {'apiVersion': 'v1', 'kind': 'ConfigMap',
            'metadata': {'name': 'voice-fixture-policy', 'namespace': 'voice-staging'},
            'immutable': True, 'data': {'policy.json': raw}},
        'owners': {name: {'policy_directory': '/etc/fixture-' + name, 'snapshot_file': '/tmp/fixture-' + name + '.json'}
                   for name in ('auth', 'user', 'notification', 'realtime')}}

def decoder(raw):
    return yaml.safe_load(raw)

class Fake:
    def __init__(self):
        self.objects = {}
        self.calls = []
        self.bad_clickhouse = False
    def get(self, kind, name):
        self.calls.append(('get', kind, name))
        return copy.deepcopy(self.objects[(kind, name)])
    def run(self, args, body=None, timeout=30):
        self.calls.append(('run', args))
        if args[0] in ('apply','create') and '--dry-run=server' in args:
            return copy.deepcopy(body)
        if args[:2] == ['get','--raw']:
            name=args[2].split('metadata.name%3D',1)[1].split('&',1)[0]
            return {'apiVersion':'v1','kind':'ConfigMapList','metadata':{'resourceVersion':'1'},'items':[copy.deepcopy(obj) for (kind,key),obj in self.objects.items() if kind=='ConfigMap' and key==name]}
        if args[0] == 'exec':
            password = 'private-authority'
            if args[1] == 'voice-postgres-0':
                if args[-2] == 'postgres': catalog = {'databases': sorted(source_plan.DATABASES), 'authenticated': True}
                else: catalog = {'columns': [['platform', 'character varying', 'NO'], ['min_supported', 'character varying', 'NO'],
                    ['latest_version', 'character varying', 'NO'], ['update_url', 'text', 'NO'], ['release_notes', 'text', 'YES'],
                    ['shorebird_patch', 'integer', 'YES'], ['updated_at', 'timestamp with time zone', 'YES']], 'primary_key': ['platform'], 'windows_seed': True}
            else:
                ddl = (SOURCE / 'docker/clickhouse/init/001_events.sql').read_text(encoding='utf-8')
                ddl = re.sub(r'^--.*$', '', ddl, flags=re.M)
                statements = {re.search(r'voice\.(\w+)', statement).group(1): statement.strip() for statement in ddl.split(';') if 'CREATE ' in statement and 'CREATE DATABASE' not in statement}
                catalog = {'data': [{'name': name, 'engine': engine, 'create_table_query': statements[name] + (' SETTINGS index_granularity = 10' if self.bad_clickhouse and name == 'events' else '')}
                    for name, engine in {'events': 'MergeTree', 'events_logical': 'View', 'dau_mv': 'AggregatingMergeTree', 'dau_mv_mv': 'MaterializedView',
                    'events_by_type_mv': 'SummingMergeTree', 'events_by_type_mv_mv': 'MaterializedView'}.items()]}
            return {'password_sha256': hashlib.sha256(password.encode()).hexdigest(), 'catalog': catalog}
        raise AssertionError('unsupported fake query')

def fixture():
    kube = Fake()
    spec = importlib.util.spec_from_file_location('canonical_secret_check', SOURCE / 'scripts/staging/check-resend-key.py')
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    values = {key: 'private-authority' for key in helper.REQUIRED_KEYS}
    values.update(AUTH_RESEND_FROM='Voice <sender@example.invalid>', USER_R2_BUCKET='voice-staging-avatars', FILE_R2_BUCKET='voice-staging-files', REALTIME_DATABASE_URL='synthetic')
    for key in values:
        if key.endswith('_DATABASE_URL'):
            values[key] = 'postgres://voice:private-authority@voice-postgres:5432/' + key.removesuffix('_DATABASE_URL').lower() + '_db?sslmode=disable'
    values['CLICKHOUSE_DSN'] = 'clickhouse://default:private-authority@voice-clickhouse:9000/voice'
    kube.objects[('Secret', 'voice-app-secrets')] = {'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {'name': 'voice-app-secrets', 'namespace': 'voice-staging', 'uid': 'app-secret', 'resourceVersion': '1'},
        'data': {key: base64.b64encode(value.encode()).decode() for key, value in values.items()}}
    endpoint = 'https://storage.example.invalid'
    for service in ('file', 'user'):
        name = 'voice-' + service
        kube.objects[('Deployment', name)] = {'apiVersion': 'apps/v1', 'kind': 'Deployment', 'metadata': {'name': name, 'namespace': 'voice-staging', 'uid': name, 'resourceVersion': '1'},
            'spec': {'replicas': 1, 'template': {'spec': {'containers': [{'name': service, 'image': 'registry/' + service + ':' + TAG,
                'env': [{'name': service.upper() + '_R2_SIGNING_ENDPOINT', 'value': endpoint}]}]}}}}
    kube.objects[('StatefulSet', 'voice-minio')] = {'apiVersion': 'apps/v1', 'kind': 'StatefulSet',
        'metadata': {'name': 'voice-minio', 'namespace': 'voice-staging', 'uid': 'minio', 'resourceVersion': '1'},
        'spec': {'template': {'spec': {'containers': [{'name': 'minio', 'env': [{'name': 'MINIO_API_CORS_ALLOW_ORIGIN', 'value': 'https://app.example.invalid'}]}]}}}}
    return kube, {'registry': 'registry', 'tag': TAG, 'release_policy': release_fixture(), 'mode': 'images-only', 'images': {}, 'generation': 'legacy', 'dataPVC': 'voice-nats-jsdata',
        's3_signing_endpoint': endpoint, 'gateway_host': '', 'livekit_host': '', 'storage_host': '', 'web_host': 'app.example.invalid'}

class SourceTests(unittest.TestCase):
    def test_store_projection_rejects_source_selected_store_drift_before_writes(self):
        for mode in ('full','app-only'):
            with self.subTest(mode=mode):
                kube,params=self.canonical_fixture(mode)
                result=source_plan.preservation_projection(SOURCE,params,decoder,kube)
                self.assertEqual(result['schema'],'voice-staging-store-projection-v1')
                self.assertTrue(all(call[0]=='get' or call[1][0]=='apply' and '--dry-run=server' in call[1]
                                    or call[1][0]=='exec' and call[1][-1]==source_plan.CH_SQL for call in kube.calls))
                kube.objects[('StatefulSet','voice-minio')]['spec']['template']['spec']['containers'][0]['image']='changed'
                with self.assertRaisesRegex(nonnats_plan.PlanError,'unsupported_canonical_change_minio-cors_voice-minio'):
                    source_plan.preservation_projection(SOURCE,params,decoder,kube)
        for kind,name,error in (('Deployment','voice-redis','unsupported_canonical_change_infra_voice-redis'),
                                ('StatefulSet','voice-clickhouse','unsupported_canonical_change_infra_voice-clickhouse'),
                                ('Job','voice-minio-create-files-bucket','unsupported_minio_bucket_job_change')):
            with self.subTest(name=name):
                kube,params=self.canonical_fixture('full')
                kube.objects[(kind,name)]['spec']['template']['spec']['containers'][0]['image']='changed'
                with self.assertRaisesRegex(nonnats_plan.PlanError,error):source_plan.preservation_projection(SOURCE,params,decoder,kube)
        kube,params=self.canonical_fixture('app-only')
        env=kube.objects[('Deployment','voice-file')]['spec']['template']['spec']['containers'][0]['env']
        next(item for item in env if item['name']=='FILE_R2_SIGNING_ENDPOINT')['value']='https://wrong.invalid'
        with self.assertRaisesRegex(nonnats_plan.PlanError,'unsupported_r2_configuration_change_file'):
            source_plan.preservation_projection(SOURCE,params,decoder,kube)
        kube,params=self.canonical_fixture('full')
        kube.objects[('Job','voice-minio-create-files-bucket')]['spec']['backoffLimit']=9
        with self.assertRaisesRegex(nonnats_plan.PlanError,'unsupported_minio_bucket_job_change'):
            source_plan.preservation_projection(SOURCE,params,decoder,kube)
        kube,params=self.canonical_fixture('full');kube.bad_clickhouse=True
        with self.assertRaisesRegex(nonnats_plan.PlanError,'canonical_clickhouse_ddl_incompatible'):
            source_plan.preservation_projection(SOURCE,params,decoder,kube)
        kube,params=self.canonical_fixture('full')
        kube.objects[('ConfigMap','voice-clickhouse-init')]['data']['001_events.sql']='changed'
        with self.assertRaisesRegex(nonnats_plan.PlanError,'unsupported_canonical_change_db-init_voice-clickhouse-init'):
            source_plan.preservation_projection(SOURCE,params,decoder,kube)

    def test_store_projection_binds_referenced_minio_credentials_without_replica_dependence(self):
        kube,params=self.canonical_fixture('app-only')
        def row(result,kind,name):return next(item for item in result['identities'] if item['kind']==kind and item['name']==name)
        before=source_plan.preservation_projection(SOURCE,params,decoder,kube)
        kube.objects[('Deployment','voice-user')]['spec']['replicas']=0
        paused=source_plan.preservation_projection(SOURCE,params,decoder,kube)
        self.assertEqual(row(before,'Deployment','voice-user')['semantic_sha256'],row(paused,'Deployment','voice-user')['semantic_sha256'])
        kube.objects[('Secret','voice-minio-credentials')]['data']['MINIO_ROOT_PASSWORD']=base64.b64encode(b'changed-credential').decode()
        changed=source_plan.preservation_projection(SOURCE,params,decoder,kube)
        self.assertNotEqual(row(paused,'Secret','voice-minio-credentials')['semantic_sha256'],row(changed,'Secret','voice-minio-credentials')['semantic_sha256'])

    def test_absent_frontend_configmaps_are_create_only_not_generic_actions(self):
        kube,params=self.canonical_fixture('full')
        names={'voice-web-runtime-config','voice-admin-runtime-config','voice-developer-portal-runtime-config'}
        for name in names:del kube.objects[('ConfigMap',name)]
        plan=source_plan.compile_plan(SOURCE,params,decoder,kube)
        row=next(row for row in plan['checks'] if row['id']=='frontends')
        created=[item for item in row['objects'] if item.get('disposition')=='create']
        self.assertEqual({item['name'] for item in created},names)
        self.assertFalse(any(a['manifest']['metadata']['name'] in names for a in plan['actions']))

    def test_compiled_absences_reach_owned_create_only_executor(self):
        import nonnats_runtime
        kube,params=self.canonical_fixture('full')
        names={'voice-web-runtime-config','voice-admin-runtime-config','voice-developer-portal-runtime-config'}
        for name in names:del kube.objects[('ConfigMap',name)]
        compiled=source_plan.compile_plan(SOURCE,params,decoder,kube)
        binding=nonnats_plan.preflight(kube,compiled,'full')
        old_run=kube.run
        def execute(args,body=None,timeout=30):
            if args[0]=='create' and '--dry-run=server' not in args:
                created=copy.deepcopy(body);name=created['metadata']['name']
                if ('ConfigMap',name) in kube.objects:raise RuntimeError('already exists')
                created['metadata'].update(uid=name+'-uid',resourceVersion='9')
                kube.objects[('ConfigMap',name)]=created
                return copy.deepcopy(created)
            return old_run(args,body,timeout)
        kube.run=execute;state={};events=[];stage=Mock()
        nonnats_runtime.create_frontends(kube,compiled,binding,state,stage,events.append,lambda:None)
        self.assertEqual(set(state['frontend_bootstrap']),names)
        self.assertEqual([e['kind'] for e in events].count('frontend_bootstrap_created'),3)
        self.assertTrue(nonnats_plan.revalidate(kube,binding))

    def test_realtime_migration_source_and_secret_are_required(self):
        kube,params=self.canonical_fixture('full')
        plan=source_plan.compile_plan(SOURCE,params,decoder,kube)
        migration=next(row for row in plan['checks'] if row['id']=='migrations')
        self.assertTrue(any(row['path'].startswith('src/backend/migrations/realtime_db/') for row in migration['sources']))
        secret=next(row for row in migration['objects'] if row['kind']=='Secret' and row['name']=='voice-app-secrets')
        self.assertIn('REALTIME_DATABASE_URL',secret['desired']['required_keys'])
        del kube.objects[('Secret','voice-app-secrets')]['data']['REALTIME_DATABASE_URL']
        with self.assertRaises(nonnats_plan.PlanError):source_plan.compile_plan(SOURCE,params,decoder,kube)

    def test_principal_publisher_requires_existing_immutable_public_document(self):
        for fault in ('missing','mutable','extra-key','empty','binary'):
            with self.subTest(fault=fault):
                kube,params=self.canonical_fixture('full')
                key=('ConfigMap',source_plan.PRINCIPAL_PUBLIC)
                public=kube.objects[key]
                if fault=='missing':del kube.objects[key]
                elif fault=='mutable':public['immutable']=False
                elif fault=='extra-key':public['data']['foreign.json']='{}'
                elif fault=='empty':public['data']['realtime.json']=''
                else:public['binaryData']={'unexpected':'YQ=='}
                with self.assertRaises(source_plan.PlanError):source_plan.compile_plan(SOURCE,params,decoder,kube)

    def test_principal_publisher_source_is_exact_and_image_is_observed_nginx(self):
        self.assertTrue(source_plan.principal_publisher_source(SOURCE,decoder))
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);folder=root/'deploy/staging';folder.mkdir(parents=True)
            raw=(SOURCE/'deploy/staging/services.yaml').read_text()
            for before,after in (('mountPath: /srv/jwks, readOnly: true','mountPath: /srv/jwks, readOnly: false'),
                                 ('name: jwks\n','name: other\n'),
                                 ('port: 8443}]\n','port: 8444}]\n'),
                                 ('root /srv/jwks;','root /etc/voice/tls;'),
                                 ('location = /realtime.json','location /')):
                with self.subTest(change=after):
                    (folder/'services.yaml').write_text(raw.replace(before,after))
                    with self.assertRaises(source_plan.PlanError):source_plan.principal_publisher_source(root,decoder)
        wanted='docker.io/library/nginx@sha256:'+'e'*64
        self.assertEqual(source_plan.principal_publisher_image(wanted),wanted)
        for image in ('nginx:stable-alpine','example.invalid/nginx@sha256:'+'e'*64,wanted+'x'):
            with self.assertRaises(source_plan.PlanError):source_plan.principal_publisher_image(image)

    def test_compiler_rejects_helper_config_private_path_even_with_enrollment(self):
        import compiler
        rows=list(yaml.safe_load_all((SOURCE/'deploy/staging/services.yaml').read_text()))
        selected=[row for row in rows if row['metadata']['name'] in (source_plan.PRINCIPAL_PUBLISHER,source_plan.PRINCIPAL_CONFIG)]
        config=next(row for row in selected if row['kind']=='ConfigMap')
        config['data']['default.conf']=config['data']['default.conf'].replace('root /srv/jwks;','root /etc/voice/tls;')
        with self.assertRaisesRegex(source_plan.PlanError,'canonical_principal_publisher_config'):
            compiler.compile_target(SOURCE,selected,'example.invalid',TAG,'full',[],
                {source_plan.PRINCIPAL_PUBLISHER+'/jwks':'docker.io/library/nginx@sha256:'+'e'*64},
                {},{source_plan.PRINCIPAL_PUBLISHER},['deploy/staging/services.yaml'])

    def test_principal_publisher_shape_tolerates_only_api_default_mode_420(self):
        # Server dry-run on k3s normalizes ConfigMap volumes with the API
        # default defaultMode 420 (0644); the same tolerance is already applied
        # for Game Integration in gis_prerequisite. The reviewed publisher shape
        # must accept that added value on the two ConfigMap volumes while every
        # other key, the explicit tls 288, and the volume count stay strict.
        def publisher_row():
            return {'apiVersion': 'apps/v1', 'kind': 'Deployment',
                'metadata': {'name': source_plan.PRINCIPAL_PUBLISHER, 'namespace': source_plan.NS},
                'spec': {'selector': {'matchLabels': {'app': source_plan.PRINCIPAL_PUBLISHER}},
                    'template': {'metadata': {'labels': {'app': source_plan.PRINCIPAL_PUBLISHER}},
                        'spec': {
                            'containers': [{'name': 'jwks', 'volumeMounts': [
                                {'name': 'public', 'mountPath': '/srv/jwks', 'readOnly': True},
                                {'name': 'tls', 'mountPath': '/etc/voice/tls', 'readOnly': True},
                                {'name': 'config', 'mountPath': '/etc/nginx/conf.d', 'readOnly': True}]}],
                            'volumes': [
                                {'name': 'public', 'configMap': {'name': source_plan.PRINCIPAL_PUBLIC,
                                    'items': [{'key': 'realtime.json', 'path': 'realtime.json'}]}},
                                {'name': 'tls', 'secret': {'secretName': 'voice-p3-principal-jwks-tls',
                                    'defaultMode': 288, 'items': [{'key': 'tls.crt', 'path': 'tls.crt'},
                                                                  {'key': 'tls.key', 'path': 'tls.key'}]}},
                                {'name': 'config', 'configMap': {'name': source_plan.PRINCIPAL_CONFIG}}]}}}}
        # The raw reviewed source shape (no defaultMode in the ConfigMap sources) passes.
        source_plan.principal_publisher_shape(publisher_row())
        # Server dry-run adds defaultMode 420 inside both ConfigMap sources;
        # tolerated, and the row is left unmutated for the compiler's reuse.
        normalized = publisher_row()
        for index in (0, 2):
            normalized['spec']['template']['spec']['volumes'][index]['configMap']['defaultMode'] = 420
        source_plan.principal_publisher_shape(normalized)
        for index in (0, 2):
            self.assertEqual(normalized['spec']['template']['spec']['volumes'][index]['configMap']['defaultMode'], 420)
        for fault in ('zero-mode', 'top-level-mode', 'wrong-mode', 'string-mode', 'tls-relaxed', 'extra-volume'):
            with self.subTest(fault=fault):
                row = publisher_row()
                volumes = row['spec']['template']['spec']['volumes']
                if fault == 'zero-mode':
                    volumes[0]['configMap']['defaultMode'] = 0
                elif fault == 'top-level-mode':
                    volumes[0]['defaultMode'] = 420
                elif fault == 'wrong-mode':
                    volumes[0]['configMap']['defaultMode'] = 384
                elif fault == 'string-mode':
                    volumes[2]['configMap']['defaultMode'] = '420'
                elif fault == 'tls-relaxed':
                    volumes[1]['secret']['defaultMode'] = 420
                else:
                    volumes.append({'name': 'extra', 'emptyDir': {}})
                with self.assertRaisesRegex(source_plan.PlanError, 'canonical_principal_publisher_shape'):
                    source_plan.principal_publisher_shape(row)

    def test_p3_principal_replay_secret_is_required(self):
        name = 'voice-p3-principal-replay'
        self.assertEqual(nonnats_plan.SECRET_CONTRACTS['principal-secrets'][name], {'password'})
        for change in ('missing-secret', 'missing-password'):
            with self.subTest(change=change):
                kube, params = self.canonical_fixture()
                if change == 'missing-secret':
                    del kube.objects[('Secret', name)]
                else:
                    del kube.objects[('Secret', name)]['data']['password']
                with self.assertRaises(nonnats_plan.PlanError):
                    source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_replay_secrets_accept_documented_empty_password(self):
        # Staging Redis has no auth (docs/DEPLOYMENT.md), so the principal
        # replay guard connects without AUTH; an empty password is the correct
        # provisioned state for all three replay contracts.
        for name in ('voice-match-squad-replay', 'voice-p3-principal-replay', 'voice-match-squad-member-replay'):
            with self.subTest(secret=name):
                self.assertEqual(nonnats_plan.SECRET_CONTRACTS['principal-secrets'][name], {'password'})
                kube, params = self.canonical_fixture()
                kube.objects[('Secret', name)]['data']['password'] = ''
                plan = source_plan.compile_plan(SOURCE, params, decoder, kube)
                descriptor = next(o for check in plan['checks'] for o in check['objects']
                                  if o['kind'] == 'Secret' and o['name'] == name)
                self.assertEqual(descriptor['desired'].get('allow_empty'), ['password'])

    def test_empty_password_is_rejected_for_non_replay_secret(self):
        kube, params = self.canonical_fixture()
        kube.objects[('Secret', 'voice-minio-credentials')]['data']['MINIO_ROOT_PASSWORD'] = ''
        with self.assertRaisesRegex(nonnats_plan.PlanError, 'required_secret_key_invalid'):
            source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_notification_principal_signing_and_tls_keys_are_required(self):
        expected = {
            'voice-notification-principal-signing': {'current.pem', 'next.pem', 'active-kid'},
            'voice-notification-principal-tls': {'tls.crt', 'tls.key'},
        }
        for name, keys in expected.items():
            self.assertEqual(nonnats_plan.SECRET_CONTRACTS['principal-secrets'][name], keys)
            for key in keys:
                with self.subTest(secret=name, key=key):
                    kube, params = self.canonical_fixture()
                    del kube.objects[('Secret', name)]['data'][key]
                    with self.assertRaises(nonnats_plan.PlanError):
                        source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_realtime_dual_leaf_monitor_ports(self):
        obj = decoder((SOURCE / 'deploy/templates/nats-realtime-acl-proof.yaml').read_bytes())
        regular, proof = obj['spec']['template']['spec']['initContainers']
        self.assertEqual(regular['args'], ['-c', '/etc/nats/leaf.conf', '-a', '127.0.0.1', '-m', '8222'])
        self.assertIn("s/^listen: 127.0.0.1:4222$/listen: 127.0.0.1:4223/", proof['args'][0])
        self.assertIn('exec nats-server -c /tmp/leaf-proof.conf -a 127.0.0.1 -m 8223', proof['args'][0])

    def test_rendered_leaf_monitoring_contract(self):
        kube, params = self.canonical_fixture()
        plan = source_plan.compile_plan(SOURCE, params, decoder, kube)
        leaves = {}
        for descriptor in (o for check in plan['checks'] for o in check['objects']):
            if descriptor['kind'] != 'Deployment': continue
            obj = descriptor['desired']
            spec = obj['spec']['template']['spec']
            for c in spec.get('initContainers', []) + spec.get('containers', []):
                if c['name'] == 'nats-leaf': leaves[descriptor['name']] = c
        self.assertEqual(set(leaves), {'voice-' + s for s in (
            'analytics', 'auth', 'bot', 'chat', 'file', 'matchmaking', 'messaging',
            'moderation', 'notification', 'realtime', 'role', 'search', 'social',
            'space', 'story', 'subscription', 'user', 'voice')})
        for leaf in leaves.values():
            self.assertEqual(leaf['args'], ['-c', '/etc/nats/leaf.conf', '-a', '127.0.0.1', '-m', '8222'])

    def test_invalid_rendered_leaf_monitoring_rejected(self):
        for change in ('missing-monitor', 'public-host', 'duplicate-port', 'config-mount', 'missing-leaf'):
            with self.subTest(change=change):
                kube, params = self.canonical_fixture()
                def invalid(raw):
                    obj = decoder(raw)
                    if obj['kind'] == 'Deployment' and obj['metadata']['name'] == 'voice-analytics':
                        spec = obj['spec']['template']['spec']
                        entries = spec.get('initContainers', []) + spec['containers']
                        leaf = next(c for c in entries if c['name'] == 'nats-leaf')
                        leaf['args'] = ['-c', '/etc/nats/leaf.conf', '-a', '127.0.0.1', '-m', '8222']
                        if change == 'missing-monitor': leaf['args'] = ['-c', '/etc/nats/leaf.conf']
                        if change == 'public-host': leaf['args'][3] = '0.0.0.0'
                        if change == 'duplicate-port': leaf['args'] += ['-m', '8223']
                        if change == 'config-mount': leaf['volumeMounts'] = []
                        if change == 'missing-leaf': leaf['name'] = 'other-leaf'
                    return obj
                with self.assertRaisesRegex(nonnats_plan.PlanError, 'canonical_leaf_monitor_invalid'):
                    source_plan.compile_plan(SOURCE, params, invalid, kube)

    def test_rendered_gateway_requires_strict_delegated_identity(self):
        kube, params = self.canonical_fixture()
        plan = source_plan.compile_plan(SOURCE, params, decoder, kube)
        gateway = next(o for r in plan['checks'] for o in r['objects']
                       if o['kind'] == 'Deployment' and o['name'] == 'voice-gateway')
        container = gateway['desired']['spec']['template']['spec']['containers'][0]
        env = {e['name']: e for e in container['env']}
        self.assertEqual(env['GATEWAY_SESSION_EPOCH_STRICT'],
                         {'name': 'GATEWAY_SESSION_EPOCH_STRICT', 'value': 'true'})
        self.assertEqual(env['GATEWAY_REDIS_ADDR']['valueFrom']['configMapKeyRef'],
                         {'name': 'voice-app-config', 'key': 'REDIS_ADDR'})
        self.assertEqual(env['GATEWAY_PRINCIPAL_ACTIVE_KID']['valueFrom']['secretKeyRef'],
                         {'name': 'voice-gateway-principal-signing', 'key': 'active-kid'})

    def test_invalid_rendered_gateway_delegation_is_rejected(self):
        for field in ('GATEWAY_SESSION_EPOCH_STRICT', 'GATEWAY_PRINCIPAL_SIGNING_KEYS_DIR',
                      'GATEWAY_PRINCIPAL_ACTIVE_KID', 'GATEWAY_REDIS_ADDR', 'false-strict', 'signer-volume'):
            with self.subTest(field=field):
                kube, params = self.canonical_fixture()
                def invalid(raw):
                    obj = decoder(raw)
                    if obj['kind'] == 'Deployment' and obj['metadata']['name'] == 'voice-gateway':
                        spec = obj['spec']['template']['spec']
                        env = spec['containers'][0]['env']
                        env[:] = [e for e in env if e['name'] != field]
                        if field == 'false-strict':
                            env[:] = [e for e in env if e['name'] != 'GATEWAY_SESSION_EPOCH_STRICT']
                            env.append({'name': 'GATEWAY_SESSION_EPOCH_STRICT', 'value': 'false'})
                        if field == 'signer-volume':
                            spec['volumes'] = [v for v in spec['volumes'] if v['name'] != 'media-signing']
                    return obj
                with self.assertRaisesRegex(nonnats_plan.PlanError, 'canonical_gateway_delegated_config_invalid'):
                    source_plan.compile_plan(SOURCE, params, invalid, kube)

    def canonical_fixture(self, mode='app-only'):
        kube, params = fixture()
        params.update(mode=mode, gateway_host='voice.comrade.click', livekit_host='livekit.comrade.click', web_host='app.comrade.click',
            developer_portal_host='developers.comrade.click', admin_host='admin.comrade.click',
            s3_signing_endpoint='https://voice.comrade.click', minio_image='minio@sha256:' + 'b' * 64,
            minio_mc_image='mc@sha256:' + 'c' * 64, minio_storage_class='local-path', minio_storage_size='20Gi')
        replacements = {'__IMAGE_REGISTRY__': 'registry', '__IMAGE_TAG__': TAG, 'IMAGE_PLACEHOLDER': 'registry/gateway:' + TAG,
            '__K_NAMESPACE__': 'voice-staging', '__NAMESPACE__': 'voice-staging', '__S3_SIGNING_ENDPOINT__': params['s3_signing_endpoint'],
            '__GATEWAY_INGRESS_HOST__': params['gateway_host'], '__DEVELOPER_PORTAL_INGRESS_HOST__': params['developer_portal_host'],
            '__WEB_INGRESS_HOST__': params['web_host'], '__ADMIN_INGRESS_HOST__': params['admin_host'], '__LIVEKIT_INGRESS_HOST__': params['livekit_host'],
            '__INGRESS_HOST__': params['gateway_host'], '__TLS_SECRET_NAME__': 'voice-gateway-tls',
            '__FILE_BUCKET__': 'voice-staging-files', '__AVATAR_BUCKET__': 'voice-staging-avatars', '__VOICE_MINIO_IMAGE__': params['minio_image'],
            '__VOICE_MINIO_MC_IMAGE__': params['minio_mc_image'], '__VOICE_MINIO_STORAGE_CLASS__': 'local-path', '__VOICE_MINIO_STORAGE_SIZE__': '20Gi',
            '__WEB_ORIGIN__': 'https://' + params['web_host'], '__LIVEKIT_API_KEY__': 'private-authority', '__LIVEKIT_API_SECRET__': 'private-authority'}
        import release_policy_wiring
        replacements.update(release_policy_wiring.replacements(params['release_policy'], TAG, 'voice-staging'))
        paths = list(source_plan.APP_SOURCES) + ['deploy/staging/developer-portal.yaml', 'deploy/staging/flutter-web.yaml', 'deploy/staging/admin.yaml',
            'deploy/staging/configmap-app.yaml', 'deploy/staging/minio.yaml', 'deploy/gateway/ingress.yaml', 'deploy/livekit/ingress.yaml', 'deploy/staging/infra.yaml']
        for path in paths:
            raw = (SOURCE / path).read_text(encoding='utf-8')
            for token, value in replacements.items(): raw = raw.replace(token, value)
            if path == 'deploy/livekit/ingress.yaml': raw = raw.replace(params['gateway_host'], params['livekit_host'])
            for obj in yaml.safe_load_all(raw):
                if obj['metadata']['name'].startswith('voice-nats'): continue
                obj['metadata'].update(uid=obj['metadata']['name'], resourceVersion='1')
                if obj['kind'] == 'Job': obj['status'] = {'succeeded': 1}
                kube.objects[(obj['kind'], obj['metadata']['name'])] = obj
        for contract in nonnats_plan.SECRET_CONTRACTS.values():
            for name, keys in contract.items():
                kube.objects[('Secret', name)] = {'apiVersion': 'v1', 'kind': 'Secret',
                    'metadata': {'name': name, 'namespace': 'voice-staging', 'uid': name, 'resourceVersion': '1'},
                    'data': {key: base64.b64encode(b'private-authority').decode() for key in keys}}
        kube.objects[('ConfigMap', source_plan.PRINCIPAL_PUBLIC)] = {
            'apiVersion': 'v1', 'kind': 'ConfigMap', 'immutable': True,
            'metadata': {'name': source_plan.PRINCIPAL_PUBLIC, 'namespace': 'voice-staging',
                         'uid': 'public-issuer-fixture', 'resourceVersion': '1'},
            'data': {'realtime.json': '{"keys":[]}'}}
        for name in ('voice-postgres', 'voice-clickhouse'):
            kube.objects[('Pod', name + '-0')] = {'apiVersion': 'v1', 'kind': 'Pod', 'metadata': {'name': name + '-0', 'namespace': 'voice-staging', 'uid': name + '-0', 'resourceVersion': '1'}, 'spec': {}}
        for (kind, name), obj in list(kube.objects.items()):
            if kind != 'StatefulSet': continue
            for template in obj['spec'].get('volumeClaimTemplates', []):
                pvc = template['metadata']['name'] + '-' + name + '-0'
                kube.objects[('PersistentVolumeClaim', pvc)] = {'apiVersion': 'v1', 'kind': 'PersistentVolumeClaim',
                    'metadata': {'name': pvc, 'namespace': 'voice-staging', 'uid': pvc, 'resourceVersion': '1'},
                    'spec': {**copy.deepcopy(template['spec']), 'volumeName': 'pv-' + pvc}, 'status': {'phase': 'Bound'}}
        ddl = (SOURCE / 'docker/clickhouse/init/001_events.sql').read_text(encoding='utf-8')
        kube.objects[('ConfigMap', 'voice-clickhouse-init')] = {'apiVersion': 'v1', 'kind': 'ConfigMap',
            'metadata': {'name': 'voice-clickhouse-init', 'namespace': 'voice-staging', 'uid': 'ch-init', 'resourceVersion': '1'}, 'data': {'001_events.sql': ddl}}
        return kube, params

    def test_full_missing_canonical_auth_secret_key_veto(self):
        kube, params = self.canonical_fixture('full')
        del kube.objects[('Secret', 'voice-app-secrets')]['data']['ACCOUNT_DELETE_TOKEN_SECRET']
        with self.assertRaises(nonnats_plan.PlanError):
            source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_full_unbound_existing_minio_pvc_veto(self):
        kube, params = self.canonical_fixture('full')
        pvc = next(obj for (kind, name), obj in kube.objects.items() if kind == 'PersistentVolumeClaim' and 'minio' in name)
        pvc['status']['phase'] = 'Pending'
        with self.assertRaises(nonnats_plan.PlanError):
            source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_full_existing_database_url_password_sync_change_veto(self):
        kube, params = self.canonical_fixture('full')
        kube.objects[('Secret', 'voice-app-secrets')]['data']['USER_DATABASE_URL'] = base64.b64encode(b'postgres://wrong').decode()
        with self.assertRaises(nonnats_plan.PlanError):
            source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_wrong_clickhouse_ddl_veto_even_all_expected_engines_present(self):
        kube, params = self.canonical_fixture('full')
        kube.bad_clickhouse = True
        with self.assertRaisesRegex(nonnats_plan.PlanError, 'clickhouse'):
            source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_canonical_app_and_full_bind_specific_source_resources(self):
        for mode in ('app-only', 'full'):
            kube, params = self.canonical_fixture(mode)
            with self.subTest(mode=mode):
                plan = source_plan.compile_plan(SOURCE, params, decoder, kube)
                self.assertEqual({r['id'] for r in plan['checks']}, set(nonnats_plan.ROW_IDS))
                frontends = next(r for r in plan['checks'] if r['id'] == 'frontends')
                self.assertEqual({o['name'] for o in frontends['objects'] if o['kind'] == 'Deployment'}, {'voice-web', 'voice-admin', 'voice-developer-portal'})
                self.assertTrue(frontends['sources'])
                self.assertNotIn('private-authority', json.dumps(plan))
                if mode == 'full': self.assertTrue(source_plan.verify_db_init(kube, plan)['verified'])

    def test_present_frontend_change_is_planned_with_requested_image(self):
        kube, params = self.canonical_fixture()
        params['images']['voice-web/web'] = 'registry/web@sha256:' + 'd' * 64
        plan = source_plan.compile_plan(SOURCE, params, decoder, kube)
        action = next(a for a in plan['actions'] if a['manifest']['metadata']['name'] == 'voice-web' and a['manifest']['kind'] == 'Deployment')
        self.assertEqual(action['manifest']['spec']['template']['spec']['containers'][0]['image'], params['images']['voice-web/web'])

    def test_canonical_app_every_container_identity_pinned_before_action(self):
        kube, params = self.canonical_fixture()
        name = 'voice-user'
        template = kube.objects[('Deployment', name)]['spec']['template']['spec']
        for container in template.get('containers', []) + template.get('initContainers', []):
            params['images'][name + '/' + container['name']] = 'registry/' + container['name'] + '@sha256:' + 'e' * 64
        plan = source_plan.compile_plan(SOURCE, params, decoder, kube)
        action = next(a for a in plan['actions'] if a['manifest']['kind'] == 'Deployment' and a['manifest']['metadata']['name'] == name)
        actual = action['manifest']['spec']['template']['spec']
        for container in actual.get('containers', []) + actual.get('initContainers', []):
            self.assertEqual(container['image'], params['images'][name + '/' + container['name']])

    def test_missing_present_frontend_veto_before_fence(self):
        kube, params = self.canonical_fixture()
        del kube.objects[('Deployment', 'voice-web')]
        with self.assertRaisesRegex(nonnats_plan.PlanError, 'voice-web'): source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_full_init_incomplete_bucket_job_veto(self):
        kube, params = self.canonical_fixture('full')
        kube.objects[('Job', 'voice-minio-create-files-bucket')]['status'] = {'active': 1}
        with self.assertRaisesRegex(nonnats_plan.PlanError, 'bucket_job_incomplete'): source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_images_changed_cors_veto(self):
        kube, params = fixture()
        params['web_host'] = 'changed.example.invalid'
        with self.assertRaisesRegex(nonnats_plan.PlanError, 'cors'): source_plan.compile_plan(SOURCE, params, decoder, kube)

    def test_images_has_required_mail_and_actual_signing_contract(self):
        kube, params = fixture()
        plan = source_plan.compile_plan(SOURCE, params, decoder, kube)
        self.assertEqual({row['id'] for row in plan['checks']}, {'auth-mail', 'signing-endpoint'})
        names = {obj['name'] for row in plan['checks'] for obj in row['objects']}
        self.assertIn('voice-app-secrets', names)
        self.assertIn('voice-file', names)
        self.assertIn('voice-user', names)
        self.assertNotIn('private-authority', json.dumps(plan))
    def test_images_signing_change_veto_is_specific(self):
        kube, params = fixture()
        params['s3_signing_endpoint'] = 'https://changed.example.invalid'
        with self.assertRaisesRegex(nonnats_plan.PlanError, 'signing'):
            source_plan.compile_plan(SOURCE, params, decoder, kube)
    def test_explicit_authority_update_not_discarded(self):
        kube, params = fixture()
        params['secret_updates'] = ['voice-app-secrets']
        with self.assertRaisesRegex(nonnats_plan.PlanError, 'authority'):
            source_plan.compile_plan(SOURCE, params, decoder, kube)
    def test_invalid_mail_actual_veto(self):
        kube, params = fixture()
        kube.objects[('Secret', 'voice-app-secrets')]['data']['AUTH_RESEND_FROM'] = base64.b64encode(b'bad-email').decode()
        with self.assertRaises(nonnats_plan.PlanError): source_plan.compile_plan(SOURCE, params, decoder, kube)

if __name__ == '__main__': unittest.main()
