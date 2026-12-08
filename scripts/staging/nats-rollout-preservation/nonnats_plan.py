"""Private non-NATS target preflight; no mutation is performed here.

Desired non-Secret objects must be API-server-normalized before use. `semantic`
removes identity/status, retaining all other fields for exact preservation.
Secret desired documents contain predicates only, never credential values.
Caller owns canonical coverage construction, guarded action apply and readiness.
"""

import base64
import copy
import hashlib
import importlib.util
import json
import re
from pathlib import Path

ROW_IDS = ('auth-mail', 'minio-credentials', 'principal-secrets', 'user-search-cursor',
           'domains', 'ingress', 'livekit-ingress', 'signing-endpoint', 'minio-cors',
           'frontends', 'app-restart', 'migrations', 'app-config', 'infra', 'db-init',
           'observability')

class PlanError(ValueError):
    pass

SCHEMA = 'nats-rollout-nonnats-v1'
BINDING_SCHEMA = 'nats-rollout-nonnats-binding-v1'
ACTION_KINDS = {'ConfigMap', 'Ingress', 'Deployment', 'StatefulSet', 'Service', 'NetworkPolicy'}
FRONTEND_BOOTSTRAP = frozenset('voice-'+name+'-runtime-config' for name in ('web','admin','developer-portal'))
FULL_ONLY = {'app-config', 'infra', 'db-init'}
OPTIONAL = {'ingress', 'livekit-ingress', 'frontends', 'observability'}
SECRET_CONTRACTS = {
    'minio-credentials': {'voice-minio-credentials': {'MINIO_ROOT_USER', 'MINIO_ROOT_PASSWORD'}},
    'user-search-cursor': {'voice-user-search-projection': {'cursor-hmac-key'}},
    'principal-secrets': {
        **{'voice-' + service + '-principal-signing': {'current.pem', 'next.pem', 'active-kid'}
           for service in ('social', 'file', 'search', 'notification', 'chat', 'role', 'space')},
        'voice-principal-ca': {'ca.crt'},
        **{'voice-' + service + '-principal-tls': {'tls.crt', 'tls.key'}
           for service in ('social', 'user', 'space', 'file', 'user-file', 'search', 'notification')},
        'voice-media-ca': {'ca.crt', 'jwks-ca.crt'},
        'voice-media-jvm-trust': {'truststore.p12'},
        'voice-media-resolver': {'token'},
        'voice-voice-principal-signing': {'current.pem', 'next.pem'},
        'voice-matchmaking-principal-signing': {'current.pem', 'next.pem', 'active-kid'},
        'voice-matchmaking-principal-jwks-tls': {'tls.crt', 'tls.key'},
        'voice-matchmaking-principal-jwks-ca': {'ca.crt'},
        'voice-matchmaking-client-tls': {'tls.crt', 'tls.key'},
        'voice-chat-match-squad-server-tls': {'tls.crt', 'tls.key'},
        'voice-voice-match-squad-server-tls': {'tls.crt', 'tls.key'},
        'voice-match-squad-replay': {'password'},
        'voice-p3-principal-replay': {'password'},
        'voice-p3-principal-trust': {'realtime-client-ca.crt', 'realtime-jwks-ca.crt',
                                     'chat-server-ca.crt', 'space-client-ca.crt', 'space-jwks-ca.crt'},
        'voice-realtime-principal-signing': {'current.pem', 'next.pem'},
        'voice-chat-realtime-p3-tls': {'tls.crt', 'tls.key'},
        'voice-realtime-p3-tls': {'tls.crt', 'tls.key'},
        'voice-p3-principal-jwks-tls': {'tls.crt', 'tls.key'},
        'voice-match-squad-member-replay': {'password'},
        'voice-gameintegration-workload-credentials': {
            'GAME_INTEGRATION_NOTIFICATION_WORKLOAD_KEY_B64',
            'GAME_INTEGRATION_REALTIME_WORKLOAD_KEY_B64',
        },
        'voice-gameintegration-principal-signing': {'current.pem', 'next.pem'},
        'voice-gameintegration-jwks-tls': {'tls.crt', 'tls.key'},
        'voice-gateway-principal-signing': {'current.pem', 'next.pem', 'active-kid'},
        **{'voice-' + name + '-tls': {'tls.crt', 'tls.key'} for name in
           ('auth-media-server', 'role-media-server', 'voice-media-server',
            'voice-media-jwks', 'voice-media-client', 'gateway-media-client',
            'chat-media-client', 'chat-media-jwks', 'role-media-client',
            'space-media-client', 'space-media-server')},
    },
}


def _fail(label):
    raise PlanError(label)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def semantic(obj):
    """Exact resource semantics after removing Kubernetes runtime identity."""
    result = copy.deepcopy(obj)
    result.pop('status', None)
    result.pop('stringData', None)
    metadata = result.get('metadata', {})
    result['metadata'] = {key: value for key, value in metadata.items()
                          if key in ('labels', 'annotations', 'ownerReferences', 'finalizers')}
    # kubectl's bookkeeping is not desired application configuration.
    annotations = result['metadata'].get('annotations', {})
    annotations.pop('kubectl.kubernetes.io/last-applied-configuration', None)
    # The Deployment controller advances this after a Pod template change;
    # client-side normalization cannot predict its runtime value.
    if result.get('kind') == 'Deployment':
        annotations.pop('deployment.kubernetes.io/revision', None)
    if not annotations:
        result['metadata'].pop('annotations', None)
    return result


def _secret(obj, desired):
    if set(desired) - {'required_keys', 'min_lengths', 'predicates', 'type', 'binary_keys', 'allow_empty'}:
        _fail('secret_predicate_invalid')
    keys = desired.get('required_keys')
    lengths = desired.get('min_lengths', {})
    predicates = desired.get('predicates', {})
    binary = desired.get('binary_keys', [])
    allow_empty = desired.get('allow_empty', [])
    if (not isinstance(keys, list) or not keys or any(not isinstance(k, str) or not k for k in keys)
            or len(set(keys)) != len(keys) or not isinstance(lengths, dict)
            or any(k not in keys or type(v) is not int or v < 1 for k, v in lengths.items())
            or not isinstance(predicates, dict) or set(predicates) - {'auth_mail'}
            or any(v is not True for v in predicates.values())
            or not isinstance(binary,list) or binary not in ([],['truststore.p12'])
            or any(k not in keys for k in binary)
            or not isinstance(allow_empty, list) or any(not isinstance(k, str) or not k for k in allow_empty)
            or len(set(allow_empty)) != len(allow_empty) or any(k not in keys for k in allow_empty)):
        _fail('secret_predicate_invalid')
    if 'type' in desired and obj.get('type', 'Opaque') != desired['type']:
        _fail('secret_type_mismatch')
    values = {}
    try:
        for key in keys:
            raw = base64.b64decode(obj['data'][key], validate=True)
            value = raw if key in binary else raw.decode('utf-8')
            if key not in allow_empty and (not value.strip() or len(value) < lengths.get(key, 1)):
                _fail('required_secret_key_invalid')
            values[key] = value
    except (KeyError, ValueError, TypeError, UnicodeError):
        _fail('required_secret_key_invalid')
    if predicates.get('auth_mail'):
        if not {'AUTH_RESEND_API_KEY', 'AUTH_RESEND_FROM'} <= set(keys):
            _fail('auth_mail_predicate_invalid')
        spec = importlib.util.spec_from_file_location('voice_mail_predicate', Path(__file__).parent.parent / 'mail-only-patch.py')
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        if not helper.valid_sender(values['AUTH_RESEND_FROM']):
            _fail('auth_mail_invalid')


def _read(kube, descriptor):
    try:
        obj = kube.get(descriptor['kind'], descriptor['name'])
        metadata = obj['metadata']
        if (obj['kind'] != descriptor['kind'] or metadata['name'] != descriptor['name']
                or metadata.get('namespace') != descriptor['namespace']
                or any(not isinstance(metadata.get(k), str) or not metadata[k] for k in ('uid', 'resourceVersion'))):
            _fail('live_object_identity_invalid')
        return obj
    except PlanError:
        raise
    except Exception:
        _fail('live_object_read_failed')

def frontend_live(kube, name):
    """Read the fixed namespace catalog; a failed or incomplete list is not absence."""
    if name not in FRONTEND_BOOTSTRAP:
        _fail('frontend_bootstrap_scope_invalid')
    try:
        response=kube.run(['get','--raw','/api/v1/namespaces/voice-staging/configmaps?fieldSelector=metadata.name%3D'+name+'&limit=2'])
        items=response.get('items') if isinstance(response,dict) else None
        metadata=response.get('metadata',{}) if isinstance(response,dict) else {}
        if (response.get('apiVersion')!='v1' or response.get('kind')!='ConfigMapList'
            or not isinstance(metadata.get('resourceVersion'),str) or not metadata['resourceVersion']
            or not isinstance(items,list) or len(items)>1 or metadata.get('continue')):
            _fail('frontend_bootstrap_catalog_invalid')
        found=[]
        seen=set()
        for obj in items:
            if (not isinstance(obj,dict) or obj.get('kind','ConfigMap')!='ConfigMap'
                or obj.get('apiVersion','v1')!='v1' or not isinstance(obj.get('metadata'),dict)):
                _fail('frontend_bootstrap_catalog_invalid')
            identity=obj['metadata']
            if (identity.get('namespace')!='voice-staging' or identity.get('name')!=name
                or identity['name'] in seen or identity.get('deletionTimestamp')):_fail('frontend_bootstrap_catalog_invalid')
            seen.add(identity['name'])
            if obj['metadata'].get('name')==name:
                if obj['metadata'].get('namespace')!='voice-staging':_fail('frontend_bootstrap_catalog_invalid')
                item=copy.deepcopy(obj)
                item.setdefault('kind','ConfigMap');item.setdefault('apiVersion','v1')
                found.append(item)
        if len(found)>1:_fail('frontend_bootstrap_catalog_invalid')
        return copy.deepcopy(found[0]) if found else None
    except PlanError:raise
    except Exception:_fail('frontend_bootstrap_catalog_unavailable')


def _matches(obj, desired):
    if obj['kind'] == 'Secret':
        _secret(obj, desired)
    elif set(desired) == {'private_semantic_sha256'}:
        if (obj['kind'] != 'ConfigMap' or not isinstance(desired['private_semantic_sha256'], str)
                or not re.fullmatch(r'[a-f0-9]{64}', desired['private_semantic_sha256'])
                or digest(semantic(obj)) != desired['private_semantic_sha256']):
            _fail('private_semantic_mismatch')
    elif semantic(obj) != desired:
        _fail('preserve_semantic_mismatch')


def _validate(plan, mode):
    if (not isinstance(plan, dict) or set(plan) != {'schema', 'mode', 'checks', 'actions'}
            or plan['schema'] != SCHEMA or plan['mode'] != mode
            or mode not in ('full', 'app-only', 'images-only')):
        _fail('plan_schema_invalid')
    checks, actions = plan['checks'], plan['actions']
    expected = {'auth-mail', 'signing-endpoint'} if mode == 'images-only' else set(ROW_IDS)
    if (not isinstance(checks, list) or any(not isinstance(r, dict) for r in checks)
            or len(checks) != len(expected) or {r.get('id') for r in checks} != expected
            or not isinstance(actions, list) or (mode == 'images-only' and actions)):
        _fail('plan_coverage_invalid')
    indexed = {}
    for action in actions:
        if not isinstance(action, dict) or set(action) != {'id', 'row', 'manifest'}:
            _fail('unsupported_action')
        manifest = action['manifest']
        if (not isinstance(action['id'], str) or not action['id'] or action['id'] in indexed
                or action['row'] not in expected or not isinstance(manifest, dict)
                or manifest.get('kind') not in ACTION_KINDS
                or manifest.get('metadata', {}).get('namespace') != 'voice-staging'
                or 'nats' in manifest.get('metadata', {}).get('name', '').lower()
                or not manifest.get('metadata', {}).get('name')
                or 'data' in manifest and manifest['kind'] != 'ConfigMap'):
            _fail('unsupported_action')
        indexed[action['id']] = action
    descriptors, used, owner_rows = [], set(), set()
    for row in checks:
        if set(row) - {'id', 'disposition', 'objects', 'reason', 'enabled', 'sources', 'evidence'}:
            _fail('plan_row_invalid')
        disposition = row.get('disposition')
        objects = row.get('objects')
        if disposition == 'skip':
            if objects != [] or not ((mode == 'app-only' and row['id'] in FULL_ONLY
                    and row.get('reason') == 'mode-inapplicable') or (row['id'] in OPTIONAL
                    and row.get('enabled') is False and row.get('reason') == 'not-requested')):
                _fail('plan_skip_invalid')
            continue
        if disposition not in ('preserve', 'action') or not isinstance(objects, list) or not objects:
            _fail('plan_row_invalid')
        for name, keys in SECRET_CONTRACTS.get(row['id'], {}).items():
            matching = [obj for obj in objects if isinstance(obj, dict)
                        and obj.get('kind') == 'Secret' and obj.get('name') == name]
            if (len(matching) != 1 or not keys <= set(matching[0].get('desired', {}).get('required_keys', []))):
                _fail('required_secret_contract_missing')
        if mode == 'app-only' and row['id'] in FULL_ONLY:
            _fail('plan_app_only_infra_invalid')
        for obj in objects:
            allowed = {'kind', 'name', 'namespace', 'desired', 'action_id', 'disposition'}
            if (not isinstance(obj, dict) or set(obj) - allowed
                    or not {'kind', 'name', 'desired'} <= set(obj)
                    or not isinstance(obj['desired'], dict) or not obj['desired']
                    or any(not isinstance(obj.get(k), str) or not obj[k] for k in ('kind', 'name'))):
                _fail('plan_object_invalid')
            obj = copy.deepcopy(obj)
            effective = obj.pop('disposition', disposition)
            if effective not in ('preserve', 'action', 'create'):
                _fail('plan_object_disposition_invalid')
            obj.setdefault('namespace', 'voice-staging')
            if obj['namespace'] != 'voice-staging':
                _fail('plan_namespace_invalid')
            if effective == 'create' and (mode not in ('full','app-only') or row['id'] != 'frontends'
                    or obj['kind'] != 'ConfigMap' or obj['name'] not in FRONTEND_BOOTSTRAP):
                _fail('frontend_bootstrap_scope_invalid')
            if row['id'] == 'auth-mail' and (obj['kind'] != 'Secret' or obj['name'] != 'voice-app-secrets'
                    or obj['desired'].get('predicates', {}).get('auth_mail') is not True):
                _fail('auth_mail_predicate_invalid')
            if effective == 'action':
                action = indexed.get(obj.get('action_id'))
                if (not action or obj['kind'] != action['manifest']['kind']
                        or obj['name'] != action['manifest']['metadata']['name']
                        or obj['desired'] != semantic(action['manifest'])):
                    _fail('action_target_mismatch')
                used.add(obj['action_id'])
                if action['row'] == row['id']:
                    owner_rows.add(obj['action_id'])
            elif 'action_id' in obj:
                _fail('preserve_action_invalid')
            descriptors.append((effective, obj))
    if used != set(indexed) or owner_rows != set(indexed):
        _fail('unconsumed_action')
    targets = {}
    for disposition, obj in descriptors:
        if obj['kind'] == 'Secret':
            continue  # Independent key predicates compose on the same authority.
        key = (obj['kind'], obj['namespace'], obj['name'])
        target = (disposition, obj['desired'])
        if key in targets and targets[key] != target:
            _fail('conflicting_row_targets')
        targets[key] = target
    return descriptors


def preflight(kube, plan, mode):
    """Return a credential-free JSON binding, or veto before any mutation."""
    try:
        descriptors = _validate(plan, mode)  # Validate every action before any live read.
        binding = {'schema': BINDING_SCHEMA, 'mode': mode, 'plan_sha256': digest(plan), 'objects': []}
        for disposition, descriptor in descriptors:
            if disposition == 'create':
                if frontend_live(kube,descriptor['name']) is not None:_fail('frontend_bootstrap_already_present')
                bound={k:descriptor[k] for k in ('kind','name','namespace')}
                bound.update({'desired':copy.deepcopy(descriptor['desired']),'disposition':'create'})
                binding['objects'].append(bound)
                continue
            obj = _read(kube, descriptor)
            current = descriptor['desired'] if disposition == 'preserve' else semantic(obj)
            _matches(obj, current)
            bound = {k: descriptor[k] for k in ('kind', 'name', 'namespace')}
            bound.update({'uid': obj['metadata']['uid'], 'resourceVersion': obj['metadata']['resourceVersion'],
                          'desired': copy.deepcopy(current), 'disposition': disposition})
            binding['objects'].append(bound)
        return binding
    except PlanError:
        raise
    except Exception:
        _fail('plan_invalid')

def revalidate(kube, binding):
    """Strictly verify the pre-fence binding immediately before paused apply."""
    try:
        if binding.get('schema') != BINDING_SCHEMA or not binding.get('objects'):
            _fail('binding_invalid')
        for descriptor in binding['objects']:
            if descriptor['disposition']=='create':
                live=frontend_live(kube,descriptor['name'])
                if 'uid' not in descriptor:
                    if live is not None:_fail('frontend_bootstrap_already_present')
                elif (live is None or live.get('metadata',{}).get('uid')!=descriptor['uid']
                      or live['metadata'].get('resourceVersion')!=descriptor.get('resourceVersion')
                      or semantic(live)!=descriptor['desired']):
                    _fail('frontend_bootstrap_created_changed')
                continue
            obj = _read(kube, descriptor)
            if any(obj['metadata'][k] != descriptor[k] for k in ('uid', 'resourceVersion')):
                _fail('live_object_identity_changed')
            _matches(obj, descriptor['desired'])
    except PlanError:
        raise
    except Exception:
        _fail('binding_invalid')
    return True
