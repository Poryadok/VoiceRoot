"""Data-only disposition record for the expanded archive (M3).

Audit gap #1 (``.agent/execplans/AUDIT_stg_rearchitecture_plan_20261216.md``):
every hardcoded cluster-evolving constant in the frozen staging path must be
dispositioned — moved to the baseline manifest, derived from manifest data,
declared a stable engine carve-out, or pinned as an immutable historical
reference — so the frozen path can be archived (M11) without losing
cluster-evolving knowledge. This module is the machine-readable record;
``archive_test.py`` closes it against the loader schema (a ``manifest``
disposition must name a real ``loader.TOP_LEVEL_KEYS`` field) and pins the
known constants against deletion.

DATA ONLY: no imports, no functions, no logic (pinned by
``test_module_is_data_only``). Frozen reference files live under
``scripts/staging/nats-rollout-preservation/``,
``scripts/staging/nats-known-baseline/`` and
``scripts/staging/stage-b-ceremony/``; they are archived LAST (M11), after
the differential oracle (M5) proves verdict equivalence.

Disposition semantics (ExecPlan "M3 implementation plan" inventory):
- ``manifest``: the value lives in a named top-level manifest schema field.
- ``derived``: computed from manifest data without a named field.
- ``carve_out``: intentionally stable engine code (not cluster-evolving).
- ``frozen_pin``: immutable historical pin that stays in frozen code.
"""

# Stable infrastructure carve-out (inventory row 14): the voiceroot registry
# prefix. The drift verifier uses it to extract bare service names for the
# roster-vs-containers check (D-M3-1). The frozen code assumes a workload
# image is exactly REGISTRY + '/' + service; a registry change is a reviewed
# PR, never a manifest revision.
REGISTRY_PREFIX = 'ghcr.io/poryadok/voiceroot/'

# One entry per frozen constant (ExecPlan "M3 implementation plan" inventory,
# 14 rows, verified against the frozen code 2026-12-16/17). ``field`` names a
# top-level loader schema field for ``manifest`` dispositions and is None
# otherwise (iff, enforced by archive_test.py).
ARCHIVE_INVENTORY = (
    {
        'constant': 'literal-22',
        'frozen_site': 'operator_retirement.py:1089,1193,1312; '
                       'stage-b-runner.py:360; stage-b-admission.sh:153',
        'disposition': 'derived',
        'home': '22 = CORE(20 = hub+gateway+18 leaves)+web+developer-portal '
                '= cohort workloads + hub: len(workloads[class==cohort]) + '
                'hub.name; membership is subsumed by the drift inventory '
                'checks (missing/unexpected workload)',
        'consumer': 'deleted-M11 (the five sites are deleted with the '
                    'frozen path, never patched in place)',
        'field': None,
    },
    {
        'constant': 'IMAGE_NAMES',
        'frozen_site': 'source_authority.py:31-33; enforced '
                       'operator_retirement.py:1228',
        'disposition': 'manifest',
        'home': 'image_roster (24 bare service names; the roster may also '
                'hold non-container names such as nats-hub-config-renderer)',
        'consumer': 'drift M3 roster-vs-containers consistency check '
                    '(D-M3-1); the roster==24 content invariant is enforced '
                    'by the M7 live capture — the M5 oracle verifies only '
                    'the synthesized manifest\'s internal consistency, not '
                    'the real image inventory — not by the drift verifier',
        'field': 'image_roster',
    },
    {
        'constant': '_DIAGNOSTIC_PHASES',
        'frozen_site': 'source_authority.py:34-40',
        'disposition': 'carve_out',
        'home': 'the phase-set derivation rule (one registry-image phase per '
                'roster entry) is stable engine code; its INPUT becomes the '
                'manifest image_roster at cutover (M11)',
        'consumer': 'M4 parameterized tests / M5 oracle pin the derivation; '
                    'dependency recorded so the roster move cannot silently '
                    'drop it',
        'field': None,
    },
    {
        'constant': 'LEAVES',
        'frozen_site': 'stage_runtime.py:18-20 (nats-known-baseline); '
                       'enforced operator_retirement.py:1436-1445',
        'disposition': 'manifest',
        'home': 'leaf_roster (18 leaf roles); actors = leaf_roster + '
                'gateway = actor_roster',
        'consumer': 'drift M2 consistency check '
                    'drift_manifest_leaf_role_unknown (leaf subset of '
                    'actors); M4 parameterized tests',
        'field': 'leaf_roster',
    },
    {
        'constant': 'DATABASES',
        'frozen_site': 'migrations.py:12-13 (auth special-case :32; '
                       'validate_plan <=len+1 :23)',
        'disposition': 'manifest',
        'home': 'migration.databases (16 DBs; a new DB is a manifest '
                'revision, not a code patch)',
        'consumer': 'drift M2 consistency check '
                    'drift_manifest_job_database_unknown; M4 parameterized '
                    'tests; frozen migrations.py tuple stays until M11',
        'field': 'migration',
    },
    {
        'constant': 'literal-16-jobs',
        'frozen_site': 'operator_retirement.py:1294',
        'disposition': 'manifest',
        'home': 'migration.jobs (live job inventory; the literal 16 at :1294 '
                'pins a historical checkpoint document and stays as a frozen '
                'pin)',
        'consumer': 'drift M2 consistency (job.database subset of '
                    'databases); M4 parameterized tests',
        'field': 'migration',
    },
    {
        'constant': 'MEDIA_ABORT_ACTIVE',
        'frozen_site': 'operator_retirement.py:897; checked :1232,1295,1376,'
                       '1428,1433',
        'disposition': 'manifest',
        'home': 'consumer_contract.digest carries the live consumer-contract '
                'digest; the frozen checks pin historical documents and stay',
        'consumer': 'deferred M7/M8 (live JetStream contract check); the '
                    '45-consumer literal moves to M4 parameterized tests',
        'field': 'consumer_contract',
    },
    {
        'constant': 'hub-custody-structure',
        'frozen_site': 'stage_runtime.py:26-40 (nats-known-baseline, '
                       'selected_store_descriptor)',
        'disposition': 'manifest',
        'home': 'hub {name, claim, pv, security} carries identity + security '
                'values; structural custody checks (single broker/volume, '
                'jsdata mount path) are engine custody carve-outs',
        'consumer': 'deferred M8 (live hub custody, D-M2-4)',
        'field': 'hub',
    },
    {
        'constant': 'retained-evidence-files',
        'frozen_site': 'operator_retirement.py:1411-1426',
        'disposition': 'manifest',
        'home': 'evidence_policy.retained_files (name -> {sha256, bytes}, '
                'the frozen mapping shape)',
        'consumer': 'deferred M7/M8 (evidence custody)',
        'field': 'evidence_policy',
    },
    {
        'constant': 'namespace',
        'frozen_site': 'guard.NS; compiler.py:306; normalize.py:44/80/155 '
                       '(guard.NS consumption; :111 is the voice-nats name '
                       'exclusion, not a namespace pin); '
                       'stage_runtime.py:23',
        'disposition': 'carve_out',
        'home': 'fixed engine constant voice-staging (fail-closed, '
                'deliberately NOT manifest data); the manifest echoes '
                'namespace and drift compares it',
        'consumer': 'drift global check drift_namespace_mismatch',
        'field': None,
    },
    {
        'constant': 'canonicalization',
        'frozen_site': 'README nats-rollout-preservation:125-131 '
                       '(revision-annotation exclusion); canonical()',
        'disposition': 'carve_out',
        'home': 'canonicalization is protocol, not data; a new '
                'churn-tolerance rule is a reviewed PR',
        'consumer': 'engine (frozen mirror)',
        'field': None,
    },
    {
        'constant': 'frozen-document-pins',
        'frozen_site': 'operator_retirement.py:894-899 '
                       '(MEDIA_ABORT_OPERATION/CHECKPOINT); '
                       'stage-b-runner.py:104 (checkpoint bfa1426b), :342 '
                       '(installed-code sha), :344 (ACL sha)',
        'disposition': 'frozen_pin',
        'home': 'immutable historical transition pins, NOT '
                'cluster-evolving; they stay in the frozen code as-is',
        'consumer': 'frozen path until the M11 archive',
        'field': None,
    },
    {
        'constant': 'engine-carve-outs',
        'frozen_site': 'audit B.1: mutation protocol, live proofs, native '
                       'JetStream byte integrity, no-replay invariants, '
                       'evidence-custody rules, source-authority CI protocol',
        'disposition': 'carve_out',
        'home': 'inherently not declarative (stable engine); only their '
                'INPUTS become manifest-driven',
        'consumer': 'engine (stable)',
        'field': None,
    },
    {
        'constant': 'registry-path',
        'frozen_site': 'source_authority.py:21 (REGISTRY)',
        'disposition': 'carve_out',
        'home': 'the ghcr.io/poryadok/voiceroot prefix is stable '
                'infrastructure; REGISTRY_PREFIX in this module is its home',
        'consumer': 'drift M3 roster check (bare-name extraction, D-M3-1)',
        'field': None,
    },
)