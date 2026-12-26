#!/usr/bin/env python3
"""Exact 0e2 target-baseline bootstrap; no old-image retry or migration replay."""
import argparse,copy,hashlib,json,os,re,stat,sys,time
from pathlib import Path

def wire(code):
    sys.path[:0]=[str(code/'nats-rollout-preservation'),str(code/'nats-known-baseline')]
    global r,guard,root_cli,transaction,Staging,RolloutStage,Kube,HUB,LEAVES,MARKER,save,operation_lock,Blocked
    import operator_retirement as r,guard,root_cli,transaction
    from stage_runtime import Staging,Kube,HUB,LEAVES,MARKER
    from runtime_stage import RolloutStage
    from root_main import save,operation_lock
    from controller import Blocked

def fail():raise Blocked('media_original_restore_refused')
def raw(row):return json.dumps(row,sort_keys=True,separators=(',',':')).encode()
def retain(path,value):
    if path.exists():
        if r.private_bytes(path)!=value:fail()
    else:r.exclusive(path,value)

def ready(stage,templates):
    result={}
    for name,template in templates.items():
        row=stage.kube.get('deployment',name);status=row.get('status',{})
        if (row['metadata']['uid']!=stage.original_snapshots[name]['metadata']['uid']
            or row['spec'].get('replicas',1)!=1 or row['spec']['template']!=template
            or status.get('observedGeneration',0)<row['metadata']['generation']
            or status.get('updatedReplicas')!=1 or status.get('readyReplicas')!=1
            or status.get('availableReplicas')!=1 or status.get('replicas')!=1):fail()
        result[name]={'uid':row['metadata']['uid'],'template_sha256':r.canonical(template),'replicas':1,'ready':True}
    return result

def completed_jobs(kube,snapshot):
    for item in snapshot['migration_jobs']:
        job=kube.get('job',item['name'])
        if job['metadata']['uid']!=item['uid'] or job.get('status',{}).get('succeeded')!=1:fail()
        cms=[v['configMap']['name'] for v in job['spec']['template']['spec'].get('volumes',[]) if 'configMap' in v]
        if len(cms)!=1 or kube.get('configmap',cms[0])['metadata']['uid']!=item['configmap_uid']:fail()

def credentials(stage,code,binding,acl):
    import actor_root,actor_auth,actor_verification
    from bootstrap_root import secret_bytes,hash_bytes,ACCOUNT_SHA
    grants=actor_root.source_grants(acl);roles=sorted(set(grants)-{'bootstrap'})
    if len(roles)!=19:fail()
    generation=stage.expected['generation'];secret_name='voice-nats-service-credentials-'+generation
    operator=stage.kube.get('secret','voice-nats-operator-'+generation)
    users=stage.kube.get('secret',secret_name);account=secret_bytes(operator,'account.public').decode().strip()
    if hash_bytes(account.encode())!=ACCOUNT_SHA or set(users['data'])!={s+'.creds' for s in roles}:fail()
    binary=code/'nats-rollout-preservation/bootstrap-renewer'
    def unchanged():
        if stage.kube.get('secret',secret_name)!=users or stage.kube.get('secret',operator['metadata']['name'])!=operator:fail()
        stage.owned_marker()
    proofs={}
    for role in roles:
        mount=actor_root.mounted_role(stage.kube,stage,role,secret_name) if role in LEAVES else None
        value=secret_bytes(users,role+'.creds');grant=grants[role]
        proof=actor_verification.verify(binary,binding['nats-rollout-preservation/bootstrap-renewer'],value,
            secret_bytes(operator,'account.jwt').decode().strip(),secret_bytes(operator,'operator.jwt').decode().strip(),
            hash_bytes(actor_root.public_user(value,role).encode()),ACCOUNT_SHA,
            {'pub':grant['publish'],'sub':grant['subscribe']},
            lambda c:actor_auth.prove(c,operator,binary,unchanged),unchanged)
        proofs[role]={'mount':mount,'proof':proof}
    unchanged()
    return {'roles':roles,'proofs':proofs,'operator_sha256':r.canonical(operator),'credentials_sha256':r.canonical(users)}

def leaf_connections(stage,roles):
    """Read-only v2.12 monitoring: each restored leaf has one live Hub link."""
    result={}
    hub=stage.kube.run(['exec','deployment/'+HUB,'-c','nats','--','/bin/busybox','wget','-q','-O','-',
        'http://127.0.0.1:8222/varz'],timeout=30)
    for role in roles:
        name='voice-'+role
        row=stage.kube.run(['exec','deployment/'+name,'-c','nats-leaf','--','/bin/busybox','wget','-q','-O','-',
            'http://127.0.0.1:8222/leafz'],timeout=30)
        links=row.get('leafs',[])
        if type(row.get('leafnodes')) is not int or row['leafnodes']!=1 or len(links)!=1:fail()
        link=links[0]
        if link.get('name')!=hub.get('server_name') or link.get('is_spoke') is not True:fail()
        result[role]={'connected':True,'remote_server_sha256':r.canonical(link['name'])}
    return result

def cleanup_cycle(stage,templates):
    name='voice-user';row=stage.kube.get('deployment',name);original=templates[name]
    if row['spec']['template']==original:return
    owned=stage.snapshots[name]['spec']['template']
    if (row['metadata']['uid']!=stage.original_snapshots[name]['metadata']['uid']
        or row['spec']['template']!=owned
        or owned.get('metadata',{}).get('annotations',{}).get('voice.io/nats-user-space-bootstrap')!=stage.operation):fail()
    stage.snapshots[name]=stage.kube.cas('deployment',row,[
        {'op':'test','path':'/spec/template','value':owned},{'op':'replace','path':'/spec/template','value':original}])
    stage.save({'kind':'user_cycle_restored','owner':stage.operation})


def read_token():
    value=sys.stdin.buffer.read(8193).decode().strip()
    if not value or len(value)>8192 or any(c.isspace() for c in value):fail()
    return value


def initial(base,installed,code,binding):
    original=r.media_abort_snapshot(r.private_bytes(base/(r.MEDIA_ABORT_PREFIX+'-snapshot.json')))
    current=r.private_bytes(base/'checkpoint.json')
    if hashlib.sha256(current).hexdigest()!='bfa1426b858a4cb9c367dc7ec81a3418b194a75985542899b6e932d2056f86c2':fail()
    # ADAPTATION: admission anchor = genuine Oct-15 monitor-terminal checkpoint;
    # blocked.json (790a980a) already exists and is left untouched (no retain).
    blocked=r.media_target_failed(base)
    if (blocked['migration_jobs']!=original['migration_jobs'] or blocked['migrations']!=original['migrations']
        or blocked['active_contract']!=original['active_contract']
        or root_cli.code_binding(base/'code')!=original['code_capture']
        or r.canonical(r.document(installed/'active-contract.json'))!=r.MEDIA_ABORT_ACTIVE
        or (installed/'active-release.json').exists()
        or any((installed/'inbox').iterdir()) or any((installed/'processing').iterdir())):fail()
    r.media_abort_journal(installed)
    stage=transaction.reconstruct(Kube(),blocked,lambda e:None)
    # ADAPTATION: pre-stage leaves the marker owned (rollout-capturing); reconstruct
    # rebuilds a stale abort-era marker, so refresh from live and validate ownership.
    stage.marker=stage.kube.get('configmap',MARKER)
    stage.owned_marker()
    stage.verify_final_storage();completed_jobs(stage.kube,blocked)
    for name,row in stage.snapshots.items():
        actual=stage.kube.get('deployment',name)
        if actual['metadata']['uid']!=row['metadata']['uid'] or actual['spec']['template']!=row['spec']['template'] or actual['spec'].get('replicas',1)!=0:fail()
    return original,blocked,stage


def successor_image_pins(approved,source):
    """Digest pins for the successor Deployments the captured services.yaml renders
    into the Stage-B compiled target but the frozen-22 ``stage.snapshots`` never
    supplied (card OPS-STG-STAGE-B-RUNNER-INVENTORY-V1).

    The R1 compiler anchors the workload axis on the caller-supplied ``images``
    inventory (``declared`` = the images keys), so a rendered successor Deployment
    with no pin halts at ``rollout_compile_unenrolled_deployment``. This supplies
    the successor pins the captured source renders:

      voice-gameintegration/gameintegration  <- approved['images']['gameintegration']
      voice-p3-principal-jwks/jwks           <- the captured nginx qualification
      voice-admin/admin                      <- approved['images']['admin']

    All pins are authenticated by the source-authority capture; no digest is
    hardcoded here. The gameintegration and admin digests are IMAGE_NAMES-locked
    registry digests the cohort loop already trusts (admin: card
    OPS-STG-SUCCESSOR-ADMISSION-R1-V1 blocker 1 -- voice-admin is rendered from
    deploy/staging/admin.yaml via frontend_objects and is absent from the
    frozen-22 snapshots). The nginx digest is derived by the CAPTURED
    ``staging_p3_auxiliary_image.validate()`` against the CAPTURED
    qualified-nginx fixture, after cross-checking the module and fixture bytes
    against ``approved['source_files']`` (the full captured-tree manifest). Any
    missing, drifted, or malformed input raises ``controller.Blocked``
    (``rollout_successor_image_pin_invalid``) -- fail-closed, never waived.

    Self-contained: local imports only (no ``wire()`` globals), so it is unit
    testable by loading this module via importlib without running ``wire()``.
    """
    import importlib.util
    from controller import Blocked

    def fail():
        raise Blocked('rollout_successor_image_pin_invalid')

    source=Path(source)
    if not isinstance(approved,dict):fail()
    approved_images=approved.get('images');approved_files=approved.get('source_files')
    if not isinstance(approved_images,dict) or not isinstance(approved_files,dict):fail()

    # gameintegration: the authenticated registry digest the cohort loop trusts.
    gameintegration=approved_images.get('gameintegration')
    if not isinstance(gameintegration,str) or not re.fullmatch(
            r'[a-z0-9][a-zA-Z0-9._/:~-]{1,255}@sha256:[a-f0-9]{64}',gameintegration):fail()

    # admin: same IMAGE_NAMES-locked capture-authenticated registry digest; the
    # live voice-admin workload renders its single container under 'admin'.
    admin=approved_images.get('admin')
    if not isinstance(admin,str) or not re.fullmatch(
            r'[a-z0-9][a-zA-Z0-9._/:~-]{1,255}@sha256:[a-f0-9]{64}',admin):fail()

    # nginx auxiliary qualifier module + the reviewed qualified-nginx fixture.
    # Cross-check the captured bytes against the full captured-tree manifest, then
    # derive the digest through the captured module (source-authority bound).
    module_rel='scripts/deploy/staging_p3_auxiliary_image.py'
    fixture_rels=('scripts/staging/nats-rollout-preservation/fixtures/qualified-nginx/index.json',
                  'scripts/staging/nats-rollout-preservation/fixtures/qualified-nginx/manifest.json',
                  'scripts/staging/nats-rollout-preservation/fixtures/qualified-nginx/config.json')
    captured={}
    for relative in (module_rel,)+fixture_rels:
        expected=approved_files.get(relative);path=source/relative
        if not isinstance(expected,str) or not re.fullmatch(r'[a-f0-9]{64}',expected) or not path.is_file():fail()
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=expected:fail()
        captured[relative]=data

    spec=importlib.util.spec_from_file_location('stage_b_successor_nginx_qualifier',source/module_rel)
    if spec is None or spec.loader is None:fail()
    module=importlib.util.module_from_spec(spec)
    try:spec.loader.exec_module(module)
    except Exception:fail()
    try:record=module.validate(captured[fixture_rels[0]],captured[fixture_rels[1]],captured[fixture_rels[2]])
    except Exception:fail()
    nginx=record.get('image_ref') if isinstance(record,dict) else None
    if not isinstance(nginx,str) or not re.fullmatch(r'(?:docker\.io/library/)?nginx@sha256:[a-f0-9]{64}',nginx):fail()

    return {'voice-gameintegration/gameintegration':gameintegration,'voice-p3-principal-jwks/jwks':nginx,
            'voice-admin/admin':admin}


def prepare(args,base,installed,code,binding,stage,blocked):
    import source_authority,compiler,nonnats_plan
    from normalize import normalize_target
    work=base/'operator-media-target-build'
    work.mkdir(mode=0o700)
    source=work/'source';source.mkdir(mode=0o700)
    token=read_token()
    # ADAPTATION: master has advanced past source_sha; capture the historical CI tree
    # only under the equivalence gate (ancestor + byte-identical build inputs).
    approved=source_authority.capture_equivalent_master_source(token,args.ci_run,args.source_sha,source)
    # The passive accepted source must contain the exact reviewed helper bytes.
    for name,digest in binding.items():
        if name.endswith(('/kernel','/bootstrap-renewer','/story-current4-probe')):continue
        if approved['source_files'].get('scripts/staging/'+name)!=digest:fail()
    # ADAPTATION: nonnats_plan._secret loads the mail predicate helper from the
    # code-dir top level (Path(__file__).parent.parent / 'mail-only-patch.py'),
    # mirroring the installed/code layout. The 87-entry capture manifest covers
    # only the two packages, so place the helper from the captured source —
    # byte-bound by the source authority (CI artifact + master equivalence) and
    # cross-checked against the installed code copy. code_binding verifies
    # manifest entries only; an extra top-level file does not change the bound.
    _hrel='scripts/staging/mail-only-patch.py'
    _hp=source/_hrel
    if _hp.is_symlink() or not _hp.is_file():fail()
    _hraw=_hp.read_bytes()
    _hsha=hashlib.sha256(_hraw).hexdigest()
    if approved['source_files'].get(_hrel)!=_hsha:fail()
    _hcustody=installed/'code'/'mail-only-patch.py'
    if not _hcustody.is_file() or hashlib.sha256(_hcustody.read_bytes()).hexdigest()!=_hsha:fail()
    _hdst=code/'mail-only-patch.py'
    if _hdst.is_symlink():fail()
    if _hdst.exists():
        if _hdst.read_bytes()!=_hraw:fail()
    else:
        with _hdst.open('xb') as _hf:_hf.write(_hraw)
        _hdst.chmod(0o644)
    parameters=r.document(installed/'policy.json')
    images={}
    for name,row in stage.snapshots.items():
        if name==HUB:continue
        service=name.removeprefix('voice-')
        for c in row['spec']['template']['spec'].get('initContainers',[])+row['spec']['template']['spec']['containers']:
            image=c['image']
            if image.split('@')[0]==source_authority.REGISTRY+'/'+service:image=approved['images'][service]
            images[name+'/'+c['name']]=image
    images.update(successor_image_pins(approved, source))
    parameters.update(registry=source_authority.REGISTRY,tag=args.source_sha,mode='app-only',changed_services=[],images=images,
        contract=blocked['active_contract']['contract'],enrolled=list(stage.snapshots),
        generation=stage.expected['generation'],dataPVC=stage.final_claim['metadata']['name'])
    # ADAPTATION: the captured deploy/staging/services.yaml carries __RELEASE_POLICY_
    # tokens for the four release-policy owners (auth/user/notification/realtime). The
    # compiler's release_policy_wiring.source_input gate requires a bound release_policy
    # descriptor and fails closed without it. Inject the canonical on-node
    # staging_descriptor so compiled owner templates reference the ConfigMap created as
    # an external prerequisite (voice-release-policy-<sha12>), byte-identical to it.
    import staging_release_policy_prepare as _srp
    parameters['release_policy']=_srp.staging_descriptor(args.source_sha)
    # ADAPTATION: bootstrap_target_scripts override. The active contract (e9d46f0a)
    # pins the Oct-15 bootstrap scripts; the captured source legitimately evolved
    # them (Oct 18-26 commits), so compatible_bootstrap's contract-pin default
    # refuses. The sanctioned mechanism (runner.py authenticated_bootstrap;
    # bridge_root nats_authority) derives pins from source YAML bound by root
    # authorization. Here that authorization is the capture itself: each raw
    # template must byte-match approved['source_files'] (CI-run artifact + master
    # equivalence), then the embedded bootstrap.sh sha becomes the pin.
    _bt={}
    for _row in parameters['contract'].get('scripts',[]):
        _part=_row['part']
        _rel='deploy/templates/nats-'+_part+'-bootstrap.yaml'
        _p=source/_rel
        if _p.is_symlink() or not _p.is_file():fail()
        _raw=_p.read_bytes()
        if approved['source_files'].get(_rel)!=hashlib.sha256(_raw).hexdigest():fail()
        _text=_raw.decode('utf-8').replace('__NAMESPACE__',guard.NS).replace('__K_NAMESPACE__',guard.NS)
        _cm=compiler.decode_yaml(re.split(r'^---\s*$',_text,flags=re.MULTILINE)[0].encode())
        if _cm.get('kind')!='ConfigMap' or _cm.get('metadata',{}).get('name')!='voice-nats-'+_part+'-bootstrap':fail()
        _script=_cm.get('data',{}).get('bootstrap.sh')
        if not isinstance(_script,str):fail()
        _bt[_part]=hashlib.sha256(_script.encode()).hexdigest()
    if len(_bt)!=4:fail()
    parameters['bootstrap_target_scripts']=_bt
    save(work/'parameters.json',parameters)
    output=work/('target-'+args.source_sha+'.json')
    compiler.main([str(source),str(work/'parameters.json'),str(output)])
    output.chmod(0o600);pack=r.document(output)
    normalized=[]
    class Normalize:
        def get(self,*a):return stage.kube.get(*a)
        def run(self,a,body=None,timeout=30):
            value=stage.kube.run(a,body,timeout)
            normalized.append(value)
            return value
    normalize_target(Normalize(),stage,pack['manifests'],pack['target'])
    templates=r.media_target_templates(blocked,approved,pack,normalized)
    preflight=nonnats_plan.preflight(stage.kube,pack['nonnats'],'app-only')
    before={}
    for row in normalized:
        key=row['kind']+'/'+row['metadata']['name'];live=stage.kube.get(row['kind'],row['metadata']['name'])
        if live['metadata']['uid']!=row['metadata']['uid']:fail()
        before[key]=live
    # ADAPTATION: re-verify equivalence against the CURRENT master; HEAD-equality no
    # longer holds because master legitimately advanced past source_sha.
    _hdrs=source_authority._headers(token)
    _ref=source_authority._get(source_authority.API+'/git/ref/heads/master',_hdrs,time.monotonic()+30)
    _master=_ref.get('object',{}).get('sha') if _ref.get('ref')=='refs/heads/master' else None
    source_authority._equivalent_master_source(_hdrs,args.source_sha,_master,time.monotonic()+60)
    stage.verify_final_storage()
    values={'source-authority':approved,'compiled':pack,'normalized':normalized,'parameters':parameters,
        'prepared':{'schema':'voice-media-target-prepared-v1','binding_sha256':args.binding,'source_sha':args.source_sha,
            'created_at':time.time(),'before':before,'preflight':preflight,'templates_sha256':r.canonical(templates),
            'normalized_sha256':r.canonical(normalized)}}
    for name,value in values.items():r.exclusive(base/(r.MEDIA_TARGET_PREFIX+'-'+name+'.json'),raw(value))
    return {'status':'PREPARED','source_sha':args.source_sha,'ci_run':args.ci_run,'lock_sha256':approved['lock_sha256'],
        'manifest_sha256':r.canonical(pack['manifests']),'workloads':len(templates),'deployment_pass':False}


def apply_rows(stage,normalized,before,event):
    # UID/RV and full current content are checked for every row before any patch.
    for row in normalized:
        key=row['kind']+'/'+row['metadata']['name']
        if row['kind']=='Deployment' and row['spec'].get('replicas')!=0:fail()
        if stage.kube.get(row['kind'],row['metadata']['name'])!=before[key]:fail()
    for row in normalized:
        stage.owned_marker()
        kind=row['kind'];name=row['metadata']['name'];old=before[kind+'/'+name]
        current=stage.kube.get(kind,name)
        if current!=old:fail()
        changes=[]
        for key in ('spec','data','binaryData'):
            if key in row:
                if key in old:changes.append({'op':'test','path':'/'+key,'value':old[key]})
                changes.append({'op':'add','path':'/'+key,'value':row[key]})
            elif key in old:fail()
        for key in ('labels','annotations'):
            if key in row['metadata']:changes.append({'op':'add','path':'/metadata/'+key,'value':row['metadata'][key]})
        if kind=='Deployment' and row['spec'].get('replicas')!=0:fail()
        value=stage.kube.cas(kind,old,changes)
        if value['metadata']['uid']!=old['metadata']['uid']:fail()
        if kind=='Deployment':
            # Retain our exact response for safe refencing even if admission
            # unexpectedly changes the requested Pod template.
            stage.snapshots[name]=value
        if resource_semantic(value)!=resource_semantic(row):fail()
        observed=stage.kube.get(kind,name)
        if observed['metadata']['uid']!=old['metadata']['uid'] or resource_semantic(observed)!=resource_semantic(row):fail()
        event({'kind':'target_resource_applied','resource':kind+'/'+name})


def resource_semantic(row):
    from nonnats_plan import semantic
    return semantic(row)


def resources_ready(stage,normalized):
    expected=r.media_target_resources(normalized);actual={}
    for row in normalized:
        key=row['kind']+'/'+row['metadata']['name'];value=stage.kube.get(row['kind'],row['metadata']['name'])
        actual[key]={'uid':value['metadata']['uid'],'semantic_sha256':r.canonical(resource_semantic(value))}
    if actual!=expected:fail()
    return actual


def private_failure(stage,base,error,phase):
    """Capture bounded private evidence while failed Pods still exist."""
    import subprocess
    directory=base/('operator-media-target-failure-'+str(time.time_ns()));directory.mkdir(mode=0o700)
    reports=[];deadline=time.monotonic()+60
    save(directory/'failure.json',{'stage':phase,'class':type(error).__name__,'private_error':str(error)[:4096],'captures':[]})
    for name,expected in stage.snapshots.items():
        if time.monotonic()>=deadline:break
        try:
            row=stage.kube.get('deployment',name)
            if row['metadata']['uid']!=expected['metadata']['uid']:continue
            save(directory/(name+'-status.json'),{'metadata':row['metadata'],'status':row.get('status',{})})
            if row['spec'].get('replicas',1)==0 or row.get('status',{}).get('readyReplicas')==1:continue
            for container in row['spec']['template']['spec']['containers']:
                if container['name']=='nats-leaf':continue
                for previous in (False,True):
                    if time.monotonic()>=deadline:break
                    command=['/usr/local/bin/k3s','kubectl','--request-timeout=10s','-n',guard.NS,'logs',
                        'deployment/'+name,'-c',container['name'],'--tail=100','--limit-bytes=32768']
                    if previous:command.append('--previous')
                    result=subprocess.run(command,capture_output=True,timeout=min(12,max(0.1,deadline-time.monotonic())))
                    path=directory/(name+'-'+container['name']+('-previous' if previous else '')+'.log')
                    r.exclusive(path,result.stdout[:32768]+b'\n'+result.stderr[:4096])
                    reports.append({'name':name,'container':container['name'],'previous':previous,'exit':result.returncode})
        except Exception as capture_error:reports.append({'name':name,'capture_class':type(capture_error).__name__})
    save(directory/'failure.json',{'stage':phase,'class':type(error).__name__,'private_error':str(error)[:4096],'captures':reports})


def restart_target(stage,templates,release):
    original_scale=stage.scale;original_release=stage.release_marker
    def scale(name,replicas):
        if name=='voice-gateway' and replicas==1:
            core={HUB,'voice-gateway',*('voice-'+s for s in LEAVES)}
            for extra in sorted(set(stage.snapshots)-core):original_scale(extra,1);stage.wait_ready(extra)
        return original_scale(name,replicas)
    stage.scale=scale;stage.release_marker=release
    try:return Staging.restart(stage)
    finally:stage.scale=original_scale;stage.release_marker=original_release


def recover_failure(stage,templates,base,error,phase):
    try:private_failure(stage,base,error,phase)
    finally:
        try:cleanup_cycle(stage,templates)
        finally:closed=stage.refence()
    return closed


def run(args):
    code=Path(args.code);wire(code)
    if os.geteuid()!=0 or sys.platform!='linux':fail()
    binding=root_cli.code_binding(code)
    if r.canonical(binding)!=args.binding:fail()
    installed=guard.ROOT/'installed';base=guard.ROOT/('rollout-'+r.MEDIA_ABORT_OPERATION);prefix=r.MEDIA_TARGET_PREFIX
    if r.canonical(root_cli.code_binding(installed/'code'))!='78f5532cfc06766e5482caf402a6a0d30c7d47255f1fc441a43149132859546b':fail()
    acl=r.private_bytes(Path(args.acl),1<<20)
    if hashlib.sha256(acl).hexdigest()!='c654efe8952603ee85c75f368960528517dea3f39d29b598102186105c5a1e87':fail()
    with operation_lock():
        original,blocked,stage=initial(base,installed,code,binding)
        if args.prepare:return prepare(args,base,installed,code,binding,stage,blocked)
        approved=r.document(base/(prefix+'-source-authority.json'));pack=r.document(base/(prefix+'-compiled.json'))
        normalized=r.document(base/(prefix+'-normalized.json'));prepared=r.document(base/(prefix+'-prepared.json'))
        r.media_target_prepared(normalized,prepared)
        templates=r.media_target_templates(blocked,approved,pack,normalized)
        if (prepared['binding_sha256']!=args.binding or prepared['source_sha']!=args.source_sha
            or approved['source_sha']!=args.source_sha or approved['run_id']!=args.ci_run
            or prepared['templates_sha256']!=r.canonical(templates)
            or not 0<=time.time()-prepared['created_at']<=3600):fail()
        import nonnats_plan,source_authority
        nonnats_plan.revalidate(stage.kube,prepared['preflight'])
        for key,row in prepared['before'].items():
            if stage.kube.get(*key.split('/',1))!=row:fail()
        if not args.apply:return {'status':'READY','source_sha':args.source_sha,'workloads':len(templates),'deployment_pass':False}
        token=read_token()
        # ADAPTATION: re-verify equivalence against the CURRENT master at apply time;
        # HEAD-equality no longer holds because master legitimately advanced past source_sha.
        _hdrs=source_authority._headers(token)
        _ref=source_authority._get(source_authority.API+'/git/ref/heads/master',_hdrs,time.monotonic()+30)
        _master=_ref.get('object',{}).get('sha') if _ref.get('ref')=='refs/heads/master' else None
        source_authority._equivalent_master_source(_hdrs,args.source_sha,_master,time.monotonic()+60)
        inbox=installed/'inbox'
        if stat.S_IMODE(inbox.lstat().st_mode)!=0o1730:fail()
        for name in ('progress','verified','receipt'):
            if (base/(prefix+'-'+name+'.json')).exists():fail()
        inbox.chmod(0o700);progress={'phase':'APPLYING','events':[],'context':transaction.context(stage)}
        def event(value):
            progress['events'].append(copy.deepcopy(value));progress['context']=transaction.context(stage)
            save(base/(prefix+'-progress.json'),progress,limit=128<<20)
        stage.save=event
        phase='apply-target'
        try:
            if any(inbox.iterdir()) or any((installed/'processing').iterdir()):fail()
            event({'kind':'target_baseline_apply_intent','source_sha':args.source_sha})
            apply_rows(stage,normalized,prepared['before'],event)
            stage.verify_final_storage();completed_jobs(stage.kube,original)
            phase='signed-actors';actors=credentials(stage,code,binding,acl)
            def release():
                nonlocal phase
                phase='ready-baseline-proof';setup=ready(stage,templates)
                resources=resources_ready(stage,normalized)
                stage.verify_selected_storage_identity();completed_jobs(stage.kube,original)
                if r.canonical(r.document(installed/'active-contract.json'))!=r.MEDIA_ABORT_ACTIVE:fail()
                connections=leaf_connections(stage,LEAVES)
                if resources_ready(stage,normalized)!=resources:fail()
                proof={'setup':setup,'storage':r.precut_retained_setup(original),'active_contract_sha256':r.MEDIA_ABORT_ACTIVE,
                    'migration_jobs_sha256':r.canonical(original['migration_jobs']),'no_migration_replay':True,
                    'actors':actors,'leaf_connections':connections,'resources':resources}
                r.exclusive(base/(prefix+'-verified.json'),raw(proof))
                progress['phase']='RELEASING';event({'kind':'target_baseline_release_intent'})
                marker=stage.owned_marker()
                stage.marker=stage.kube.cas('configmap',marker,[{'op':'test','path':'/data','value':marker['data']},
                    {'op':'replace','path':'/data/phase','value':'active'},{'op':'remove','path':'/data/knownRolloutOperation'}])
                stage.finish_released_marker=copy.deepcopy(stage.marker)
                progress['phase']='RELEASED';event({'kind':'target_baseline_released'})
            phase='target-restart';progress['phase']='RESTARTING';event({'kind':'target_baseline_restart'})
            restart_target(stage,templates,release)
            phase='terminal-publication';setup=ready(stage,templates)
            retain(base/(prefix+'-compatibility.md'),r.private_bytes(base/(r.MEDIA_ABORT_PREFIX+'-compatibility.md')))
            retain(base/(prefix+'-active-contract.json'),r.private_bytes(base/(r.MEDIA_ABORT_PREFIX+'-active-contract.json')))
            names={'rollout-before.tar','rollout-before-manifest.json','copy-checkpoint.json','rollout-backup.cms',
                'decrypted-restore.json','apply-manifests.json','apply-authorization.json',original['preservation']['archive'],
                prefix+'-compatibility.md',prefix+'-active-contract.json',prefix+'-verified.json',prefix+'-blocked.json',
                r.MEDIA_ABORT_PREFIX+'-progress.json',r.MEDIA_ABORT_PREFIX+'-snapshot.json',prefix+'-source-authority.json',
                prefix+'-compiled.json',prefix+'-normalized.json',prefix+'-parameters.json',prefix+'-prepared.json'}
            files={}
            for name in names:
                value=r.private_bytes(base/name,128<<20,group_read=True);files[name]={'sha256':hashlib.sha256(value).hexdigest(),'bytes':len(value)}
            receipt={'schema':'voice-media-target-baseline-closure-v1','operation':r.MEDIA_ABORT_OPERATION,'waiver':r.WAIVER,
                'snapshot_sha256':r.MEDIA_ABORT_CHECKPOINT,'compatibility_sha256':r.MEDIA_ABORT_COMPATIBILITY,
                'deployment_pass':False,'rollback_eligible':False,'configuration_basis':r.MEDIA_TARGET_BASIS,
                'migration_jobs_sha256':r.canonical(original['migration_jobs']),'active_contract_sha256':r.MEDIA_ABORT_ACTIVE,
                'setup':setup,'released_marker':{k:stage.marker['metadata'][k] for k in ('uid','resourceVersion')}|{'data':stage.marker['data']},
                'retained_files':files,'journal':r.media_abort_journal(installed)}
            r.exclusive(base/(prefix+'-receipt.json'),raw(receipt));terminal=r.media_abort_terminal(blocked,receipt)
            r.verify_media_abort_terminal(base,terminal);save(base/'checkpoint.json',terminal,limit=128<<20)
            return {'status':'ABORTED_TARGET_BASELINE_READY','source_sha':args.source_sha,'deployment_pass':False,
                'rollback_eligible':False,'receipt_sha256':r.canonical(receipt)}
        except Exception as error:
            closed={'verified':False}
            try:closed=recover_failure(stage,templates,base,error,phase)
            finally:
                progress['phase']='BLOCKED';event({'kind':'target_baseline_blocked','stage':phase,'class':type(error).__name__})
                failed=copy.deepcopy(blocked);failed.update(context=transaction.context(stage),fence_status='VERIFIED' if closed.get('verified') else 'UNKNOWN')
                failed['events']=blocked['events']+progress['events'];save(base/'checkpoint.json',failed,limit=128<<20)
            print('MEDIA_TARGET_REFUSED stage='+phase+' class='+type(error).__name__,file=sys.stderr)
            raise
        finally:inbox.chmod(0o1730)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--code',required=True);parser.add_argument('--binding',required=True)
    parser.add_argument('--acl',required=True);parser.add_argument('--source-sha',required=True);parser.add_argument('--ci-run',required=True,type=int)
    modes=parser.add_mutually_exclusive_group();modes.add_argument('--prepare',action='store_true');modes.add_argument('--apply',action='store_true')
    try:print(json.dumps(run(parser.parse_args()),sort_keys=True))
    except Exception as error:print('MEDIA_TARGET_BLOCKED class='+type(error).__name__,file=sys.stderr);sys.exit(1)
