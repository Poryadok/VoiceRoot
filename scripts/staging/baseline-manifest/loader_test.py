import copy
import tempfile
import unittest
from pathlib import Path

import yaml

import loader


EXPECTED_SCHEMA = "voice-staging-baseline-manifest-v1"


def valid_waiver():
    return {
        "subject": "voice-chat",
        "field_path": "spec.replicas",
        "digest": "a" * 64,
        "expiry": "2027-01-01T00:00:00Z",
        "signer": "owner",
    }


def valid_manifest():
    return {
        "schema": loader.SCHEMA,
        "revision": 1,
        "supersedes": None,
        "generated_from": {
            "captured_at": "2026-12-16T12:00:00Z",
            "capture_digest": "f" * 64,
            "source_sha": "a" * 40,
            "verifier_version": "0.1.0",
        },
        "namespace": "voice-staging",
        "marker": {
            "name": "voice-nats-generation",
            "uid": "cbafb90c-1111-2222-3333-444455556666",
            "data": {
                "knownRolloutOperation": "d859e8ed8238",
                "generation": "r20261210a",
                "dataPVC": "voice-nats-jsdata-d20261014a83c5bdb",
            },
        },
        "workloads": [
            {
                "name": "voice-chat",
                "kind": "Deployment",
                "class": "cohort",
                "lifecycle": {
                    "ceremony_replicas": 1,
                    "steady_replicas": 1,
                },
                "uid": "3f2a1b4c-5d6e-7f80-91a2-b3c4d5e6f708",
                "containers": [
                    {
                        "name": "voice",
                        "image": "ghcr.io/poryadok/voiceroot/voice:1.2.3",
                        "digest": "sha256:" + "a" * 64,
                    }
                ],
                "pvc": None,
            },
            {
                "name": "voice-admin",
                "kind": "Deployment",
                "class": "successor",
                "lifecycle": {
                    "ceremony_replicas": 1,
                    "steady_replicas": 1,
                },
                "uid": "4a3b2c1d-5e6f-7081-92a3-b4c5d6e7f809",
                "containers": [
                    {
                        "name": "admin",
                        "image": "ghcr.io/poryadok/voiceroot/voice-admin:1.2.3",
                        "digest": "sha256:" + "b" * 64,
                    }
                ],
                "pvc": None,
            },
        ],
        "image_roster": ["chat", "admin", "voice", "auth", "gateway"],
        "actor_roster": ["gateway", "chat-worker", "admin-worker"],
        "leaf_roster": ["chat-worker", "admin-worker"],
        "proof_requirements": {
            "chat-worker": ["readiness"],
        },
        "migration": {
            "databases": ["bot", "story", "chat"],
            "jobs": [
                {
                    "name": "bot-migrate",
                    "database": "bot",
                    "files_hash": "b" * 64,
                }
            ],
        },
        "consumer_contract": {
            "digest": "c" * 64,
            "streams_subjects_durables": {
                "voice-chat.v1": {
                    "voice.chat": ["chat-worker"],
                }
            },
            "additive_rule": "contract-v1-additive",
        },
        "hub": {
            "name": "voice-nats-pvc-candidate",
            "claim": "voice-nats-jsdata-d20261014a83c5bdb",
            "pv": "pvc-8c1f2e3a-0000-1111-2222-333344445555",
            "security": {
                "fsGroup": 10000,
                "fsGroupChangePolicy": "OnRootMismatch",
                "runAsUser": 10000,
                "runAsGroup": 10000,
                "runAsNonRoot": True,
            },
        },
        "evidence_policy": {
            "retained_files": {
                "rollout-before.tar": {
                    "sha256": "d" * 64,
                    "bytes": 1024,
                }
            }
        },
        "waivers": [],
        "review": {
            "reviewer": "owner",
            "evidence": "tt:attachment:e3661878",
            "gis_provenance_ref": "e" * 64,
        },
    }


def _delete_path(value, path):
    current = value
    for part in path[:-1]:
        current = current[part]
    del current[path[-1]]


def _set_path(value, path, replacement):
    current = value
    for part in path[:-1]:
        current = current[part]
    current[path[-1]] = replacement


def _pvc(**overrides):
    pvc = {
        "name": "voice-nats-data",
        "uid": "8c1f2e3a-0000-1111-2222-333344445555",
        "claimName": "voice-nats-jsdata-d20261014a83c5bdb",
    }
    pvc.update(overrides)
    return pvc


def _with_pvc(manifest, pvc):
    manifest["workloads"][0]["pvc"] = pvc


def _with_waiver(manifest, waiver):
    manifest["waivers"] = [waiver]


def _missing_pvc_claim_name(manifest):
    _with_pvc(manifest, _pvc())
    _delete_path(manifest, ("workloads", 0, "pvc", "claimName"))


def _unknown_pvc_field(manifest):
    _with_pvc(manifest, _pvc(extra="not-allowed"))


def _missing_waiver_field_path(manifest):
    _with_waiver(manifest, valid_waiver())
    _delete_path(manifest, ("waivers", 0, "field_path"))


def _unknown_waiver_field(manifest):
    waiver = valid_waiver()
    waiver["extra"] = "not-allowed"
    _with_waiver(manifest, waiver)


class LoaderTest(unittest.TestCase):
    def _load_text(self, text):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.yaml"
            path.write_text(text, encoding="utf-8")
            return loader.load_manifest(str(path))

    def _load_manifest(self, manifest):
        text = yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True)
        return self._load_text(text)

    def _load_path(self, path):
        return loader.load_manifest(str(path))

    def assert_rejects(self, reason, *, manifest=None, text=None, path=None):
        supplied = [value is not None for value in (manifest, text, path)]
        self.assertEqual(1, sum(supplied))
        with self.assertRaises(loader.ManifestError) as context:
            if text is not None:
                self._load_text(text)
            elif manifest is not None:
                self._load_manifest(manifest)
            else:
                self._load_path(path)
        error = context.exception
        self.assertEqual(reason, error.reason)
        self.assertTrue(str(error))

    def test_schema_constant_matches_contract(self):
        self.assertEqual(EXPECTED_SCHEMA, loader.SCHEMA)

    def test_valid_manifest_round_trips(self):
        manifest = valid_manifest()
        loaded = self._load_manifest(manifest)
        self.assertEqual(manifest, loaded)
        self.assertEqual(
            {
                "schema", "revision", "supersedes", "generated_from",
                "namespace", "marker", "workloads", "image_roster",
                "actor_roster", "leaf_roster", "proof_requirements",
                "migration", "consumer_contract", "hub", "evidence_policy",
                "waivers", "review",
            },
            set(loaded),
        )

    def test_valid_pvc_object_round_trips(self):
        manifest = valid_manifest()
        _with_pvc(manifest, _pvc())
        self.assertEqual(manifest, self._load_manifest(manifest))

    def test_returned_manifest_is_deep_copy(self):
        manifest = valid_manifest()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.yaml"
            path.write_text(
                yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True),
                encoding="utf-8",
            )
            first = loader.load_manifest(str(path))
            self.assertIs(dict, type(first))
            _set_path(first, ("marker", "data", "generation"), "tampered")
            _set_path(
                first,
                ("workloads", 0, "containers", 0, "image"),
                "tampered",
            )
            first["image_roster"].append("tampered")

            second = loader.load_manifest(str(path))

        self.assertEqual(manifest, second)

    def test_missing_file_raises_unreadable(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.yaml"
            self.assert_rejects(
                "baseline_manifest_unreadable",
                path=missing,
            )

    def test_directory_path_raises_unreadable(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assert_rejects(
                "baseline_manifest_unreadable",
                path=directory,
            )

    def test_non_path_argument_raises_unreadable(self):
        with self.assertRaises(loader.ManifestError) as context:
            loader.load_manifest(12345)
        self.assertEqual(
            "baseline_manifest_unreadable",
            context.exception.reason,
        )
        self.assertTrue(str(context.exception))

    def test_broken_yaml_raises_yaml_error(self):
        self.assert_rejects(
            "baseline_manifest_yaml_error",
            text="schema: [1, 2\n",
        )

    def test_multiple_yaml_documents_raise_yaml_error(self):
        text = yaml.safe_dump(valid_manifest(), sort_keys=False)
        text += "---\nschema: voice-staging-baseline-manifest-v2\n"
        self.assert_rejects("baseline_manifest_yaml_error", text=text)

    def test_unsafe_python_tag_raises_yaml_error(self):
        self.assert_rejects(
            "baseline_manifest_yaml_error",
            text="schema: !!python/object/apply:os.system ['id']\n",
        )

    def test_unsafe_tag_is_not_constructed(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "pwned"
            text = f"schema: !!python/object/apply:os.mkdir ['{target}']\n"
            self.assert_rejects(
                "baseline_manifest_yaml_error",
                text=text,
            )
            self.assertFalse(target.exists())

    def test_deeply_nested_yaml_rejected(self):
        depth = 5000
        text = "schema: " + "{" * depth + "}" * depth + "\n"
        self.assert_rejects(
            "baseline_manifest_yaml_error",
            text=text,
        )

    def test_oversized_integer_value_rejected(self):
        self.assert_rejects(
            "baseline_manifest_yaml_error",
            text="supersedes: " + "9" * 5000 + "\n",
        )

    def test_out_of_range_yaml_timestamp_rejected(self):
        self.assert_rejects(
            "baseline_manifest_yaml_error",
            text="schema: 2026-99-01\n",
        )

    def test_empty_file_raises_not_object(self):
        self.assert_rejects("baseline_manifest_not_object", text="")

    def test_comments_only_file_raises_not_object(self):
        self.assert_rejects(
            "baseline_manifest_not_object",
            text="# no documents here\n",
        )

    def test_top_level_sequence_raises_not_object(self):
        self.assert_rejects(
            "baseline_manifest_not_object",
            text="- one\n- two\n",
        )

    def test_top_level_scalar_raises_not_object(self):
        self.assert_rejects(
            "baseline_manifest_not_object",
            text="just-a-string\n",
        )

    def test_duplicate_top_level_key_rejected(self):
        text = yaml.safe_dump(valid_manifest(), sort_keys=False)
        text += "namespace: voice-staging\n"
        self.assert_rejects("baseline_manifest_duplicate_key", text=text)

    def test_duplicate_nested_key_rejected(self):
        text = yaml.safe_dump(valid_manifest(), sort_keys=False)
        text = text.replace(
            "  name: voice-nats-generation\n",
            "  name: voice-nats-generation\n"
            "  name: voice-nats-generation\n",
            1,
        )
        self.assert_rejects("baseline_manifest_duplicate_key", text=text)

    def test_missing_top_level_field_rejected(self):
        for key in (
            "schema", "revision", "supersedes", "generated_from",
            "namespace", "marker", "workloads", "image_roster",
            "actor_roster", "leaf_roster", "proof_requirements",
            "migration", "consumer_contract", "hub", "evidence_policy",
            "waivers", "review",
        ):
            with self.subTest(key=key):
                manifest = valid_manifest()
                del manifest[key]
                self.assert_rejects(
                    "baseline_manifest_missing_field",
                    manifest=manifest,
                )

    def test_unknown_top_level_field_rejected(self):
        manifest = valid_manifest()
        manifest["unexpected"] = True
        self.assert_rejects(
            "baseline_manifest_unknown_field",
            manifest=manifest,
        )

    def test_mixed_type_unknown_keys_rejected(self):
        text = yaml.safe_dump(valid_manifest(), sort_keys=False)
        text += "42: unexpected\nzzz-extra: unexpected\n"
        self.assert_rejects(
            "baseline_manifest_unknown_field",
            text=text,
        )

    def test_missing_nested_field_rejected(self):
        cases = {
            "generated_from.captured_at": lambda manifest: _delete_path(
                manifest,
                ("generated_from", "captured_at"),
            ),
            "generated_from.capture_digest": lambda manifest: _delete_path(
                manifest,
                ("generated_from", "capture_digest"),
            ),
            "generated_from.source_sha": lambda manifest: _delete_path(
                manifest,
                ("generated_from", "source_sha"),
            ),
            "marker.uid": lambda manifest: _delete_path(
                manifest,
                ("marker", "uid"),
            ),
            "marker.data.generation": lambda manifest: _delete_path(
                manifest,
                ("marker", "data", "generation"),
            ),
            "marker.data": lambda manifest: _delete_path(
                manifest,
                ("marker", "data"),
            ),
            "workload.name": lambda manifest: _delete_path(
                manifest,
                ("workloads", 0, "name"),
            ),
            "workload.lifecycle": lambda manifest: _delete_path(
                manifest,
                ("workloads", 0, "lifecycle"),
            ),
            "container.digest": lambda manifest: _delete_path(
                manifest,
                ("workloads", 0, "containers", 0, "digest"),
            ),
            "pvc.claimName": _missing_pvc_claim_name,
            "migration.job.files_hash": lambda manifest: _delete_path(
                manifest,
                ("migration", "jobs", 0, "files_hash"),
            ),
            "consumer_contract.additive_rule": lambda manifest: _delete_path(
                manifest,
                ("consumer_contract", "additive_rule"),
            ),
            "hub.security.fsGroup": lambda manifest: _delete_path(
                manifest,
                ("hub", "security", "fsGroup"),
            ),
            "evidence.sha256": lambda manifest: _delete_path(
                manifest,
                ("evidence_policy", "retained_files", "rollout-before.tar", "sha256"),
            ),
            "evidence_policy.retained_files": lambda manifest: _delete_path(
                manifest,
                ("evidence_policy", "retained_files"),
            ),
            "waiver.field_path": _missing_waiver_field_path,
            "review.reviewer": lambda manifest: _delete_path(
                manifest,
                ("review", "reviewer"),
            ),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                self.assert_rejects(
                    "baseline_manifest_missing_field",
                    manifest=manifest,
                )

    def test_unknown_nested_field_rejected(self):
        cases = {
            "generated_from": lambda manifest: manifest["generated_from"].__setitem__(
                "extra", True
            ),
            "marker": lambda manifest: manifest["marker"].__setitem__("extra", True),
            "marker.data": lambda manifest: manifest["marker"]["data"].__setitem__(
                "extra", True
            ),
            "workload": lambda manifest: manifest["workloads"][0].__setitem__(
                "extra", True
            ),
            "container": lambda manifest: manifest["workloads"][0]["containers"][
                0
            ].__setitem__("extra", True),
            "pvc": _unknown_pvc_field,
            "migration": lambda manifest: manifest["migration"].__setitem__(
                "extra", True
            ),
            "migration.job": lambda manifest: manifest["migration"]["jobs"][
                0
            ].__setitem__("extra", True),
            "consumer_contract": lambda manifest: manifest[
                "consumer_contract"
            ].__setitem__("extra", True),
            "hub": lambda manifest: manifest["hub"].__setitem__("extra", True),
            "hub.security": lambda manifest: manifest["hub"]["security"].__setitem__(
                "extra", True
            ),
            "evidence.file": lambda manifest: manifest[
                "evidence_policy"
            ]["retained_files"]["rollout-before.tar"].__setitem__("extra", True),
            "waiver": _unknown_waiver_field,
            "review": lambda manifest: manifest["review"].__setitem__("extra", True),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                self.assert_rejects(
                    "baseline_manifest_unknown_field",
                    manifest=manifest,
                )

    def test_malformed_schema_string_rejected(self):
        manifest = valid_manifest()
        manifest["schema"] = "voice-staging-baseline-manifest-v2"
        self.assert_rejects(
            "baseline_manifest_schema_unsupported",
            manifest=manifest,
        )

    def test_namespace_mismatch_rejected(self):
        manifest = valid_manifest()
        manifest["namespace"] = "production"
        self.assert_rejects(
            "baseline_manifest_namespace_mismatch",
            manifest=manifest,
        )

    def test_marker_name_mismatch_rejected(self):
        manifest = valid_manifest()
        manifest["marker"]["name"] = "voice-nats-generation-old"
        self.assert_rejects(
            "baseline_manifest_marker_name_mismatch",
            manifest=manifest,
        )

    def test_invalid_revision_rejected(self):
        for revision in (0, -1, "1"):
            with self.subTest(revision=revision):
                manifest = valid_manifest()
                manifest["revision"] = revision
                self.assert_rejects(
                    "baseline_manifest_bad_lineage",
                    manifest=manifest,
                )

    def test_supersedes_must_precede_revision(self):
        for supersedes in (2, 3):
            with self.subTest(supersedes=supersedes):
                manifest = valid_manifest()
                manifest["revision"] = 2
                manifest["supersedes"] = supersedes
                self.assert_rejects(
                    "baseline_manifest_bad_lineage",
                    manifest=manifest,
                )

    def test_supersedes_positive_predecessor_round_trips(self):
        manifest = valid_manifest()
        manifest["revision"] = 2
        manifest["supersedes"] = 1
        self.assertEqual(manifest, self._load_manifest(manifest))

    def test_supersedes_below_one_rejected(self):
        for supersedes in (-1, 0):
            with self.subTest(supersedes=supersedes):
                manifest = valid_manifest()
                manifest["revision"] = 2
                manifest["supersedes"] = supersedes
                self.assert_rejects(
                    "baseline_manifest_bad_lineage",
                    manifest=manifest,
                )

    def test_non_int_supersedes_rejected(self):
        manifest = valid_manifest()
        manifest["revision"] = 2
        manifest["supersedes"] = "1"
        self.assert_rejects(
            "baseline_manifest_bad_lineage",
            manifest=manifest,
        )

    def test_bool_rejected_for_int_fields(self):
        cases = {
            "revision": (
                lambda manifest: manifest.__setitem__("revision", True),
                "baseline_manifest_bad_lineage",
            ),
            "supersedes": (
                lambda manifest: (
                    manifest.__setitem__("revision", 2),
                    manifest.__setitem__("supersedes", True),
                ),
                "baseline_manifest_bad_lineage",
            ),
            "ceremony_replicas": (
                lambda manifest: manifest["workloads"][0]["lifecycle"].__setitem__(
                    "ceremony_replicas", True
                ),
                "baseline_manifest_bad_type",
            ),
            "steady_replicas": (
                lambda manifest: manifest["workloads"][0]["lifecycle"].__setitem__(
                    "steady_replicas", False
                ),
                "baseline_manifest_bad_type",
            ),
            "fsGroup": (
                lambda manifest: manifest["hub"]["security"].__setitem__(
                    "fsGroup", True
                ),
                "baseline_manifest_bad_type",
            ),
            "runAsUser": (
                lambda manifest: manifest["hub"]["security"].__setitem__(
                    "runAsUser", True
                ),
                "baseline_manifest_bad_type",
            ),
            "runAsGroup": (
                lambda manifest: manifest["hub"]["security"].__setitem__(
                    "runAsGroup", True
                ),
                "baseline_manifest_bad_type",
            ),
            "evidence.bytes": (
                lambda manifest: manifest["evidence_policy"]["retained_files"][
                    "rollout-before.tar"
                ].__setitem__("bytes", True),
                "baseline_manifest_bad_type",
            ),
        }
        for name, (mutate, reason) in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                self.assert_rejects(reason, manifest=manifest)

    def test_tampered_capture_digest_rejected(self):
        for digest in ("f" * 63 + "g", "F" * 64, "f" * 63):
            with self.subTest(digest=digest):
                manifest = valid_manifest()
                manifest["generated_from"]["capture_digest"] = digest
                self.assert_rejects(
                    "baseline_manifest_bad_hash",
                    manifest=manifest,
                )

    def test_bad_source_sha_rejected(self):
        for sha in ("a" * 39, "a" * 41, "A" * 40, "g" * 40):
            with self.subTest(sha=sha):
                manifest = valid_manifest()
                manifest["generated_from"]["source_sha"] = sha
                self.assert_rejects(
                    "baseline_manifest_bad_sha",
                    manifest=manifest,
                )

    def test_bad_timestamp_fields_rejected(self):
        manifest = valid_manifest()
        manifest["generated_from"]["captured_at"] = "not-a-timestamp"
        self.assert_rejects(
            "baseline_manifest_bad_timestamp",
            manifest=manifest,
        )

        manifest = valid_manifest()
        _with_waiver(manifest, valid_waiver())
        manifest["waivers"][0]["expiry"] = "not-a-timestamp"
        self.assert_rejects(
            "baseline_manifest_bad_timestamp",
            manifest=manifest,
        )

    def test_bad_hash_fields_rejected(self):
        cases = {
            "consumer_contract.digest": lambda manifest: manifest[
                "consumer_contract"
            ].__setitem__("digest", "c" * 63 + "g"),
            "migration.job.files_hash": lambda manifest: manifest["migration"][
                "jobs"
            ][0].__setitem__("files_hash", "b" * 63 + "g"),
            "evidence.sha256": lambda manifest: manifest["evidence_policy"][
                "retained_files"
            ]["rollout-before.tar"].__setitem__("sha256", "d" * 63 + "g"),
            "consumer_contract.digest.uppercase": lambda manifest: manifest[
                "consumer_contract"
            ].__setitem__("digest", "C" * 64),
            "migration.job.files_hash.uppercase": lambda manifest: manifest[
                "migration"
            ]["jobs"][0].__setitem__("files_hash", "B" * 64),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                self.assert_rejects(
                    "baseline_manifest_bad_hash",
                    manifest=manifest,
                )

        manifest = valid_manifest()
        _with_waiver(manifest, valid_waiver())
        manifest["waivers"][0]["digest"] = "a" * 63 + "g"
        self.assert_rejects(
            "baseline_manifest_bad_hash",
            manifest=manifest,
        )

    def test_bad_container_digest_rejected(self):
        digests = (
            "sha256:" + "A" * 64,
            "sha256:" + "a" * 63,
            "sha256" + "a" * 64,
            "a" * 64,
            "sha512:" + "a" * 64,
        )
        for digest in digests:
            with self.subTest(digest=digest):
                manifest = valid_manifest()
                manifest["workloads"][0]["containers"][0]["digest"] = digest
                self.assert_rejects(
                    "baseline_manifest_bad_digest",
                    manifest=manifest,
                )

    def test_bad_choice_fields_rejected(self):
        cases = {
            "workload.kind": lambda manifest: manifest["workloads"][0].__setitem__(
                "kind", "ReplicaSet"
            ),
            "workload.class": lambda manifest: manifest["workloads"][0].__setitem__(
                "class", "core"
            ),
            "ceremony_replicas": lambda manifest: manifest["workloads"][
                0
            ]["lifecycle"].__setitem__("ceremony_replicas", -1),
            "steady_replicas": lambda manifest: manifest["workloads"][
                0
            ]["lifecycle"].__setitem__("steady_replicas", -1),
            "fsGroup": lambda manifest: manifest["hub"]["security"].__setitem__(
                "fsGroup", -1
            ),
            "runAsUser": lambda manifest: manifest["hub"]["security"].__setitem__(
                "runAsUser", -1
            ),
            "runAsGroup": lambda manifest: manifest["hub"]["security"].__setitem__(
                "runAsGroup", -1
            ),
            "fsGroupChangePolicy": lambda manifest: manifest["hub"][
                "security"
            ].__setitem__("fsGroupChangePolicy", "Never"),
            "evidence.bytes": lambda manifest: manifest["evidence_policy"][
                "retained_files"
            ]["rollout-before.tar"].__setitem__("bytes", -1),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                self.assert_rejects(
                    "baseline_manifest_bad_choice",
                    manifest=manifest,
                )

    def test_bad_types_for_scalar_fields_rejected(self):
        cases = {
            "verifier_version": lambda manifest: manifest["generated_from"].__setitem__(
                "verifier_version", 1
            ),
            "captured_at": lambda manifest: manifest["generated_from"].__setitem__(
                "captured_at", 1
            ),
            "marker.data.generation": lambda manifest: manifest["marker"][
                "data"
            ].__setitem__("generation", 1),
            "workload.uid": lambda manifest: manifest["workloads"][0].__setitem__(
                "uid", 1
            ),
            "ceremony_replicas": lambda manifest: manifest["workloads"][
                0
            ]["lifecycle"].__setitem__("ceremony_replicas", "1"),
            "image_roster.entry": lambda manifest: manifest["image_roster"].__setitem__(
                0, 1
            ),
            "proof_requirements.key": lambda manifest: manifest.__setitem__(
                "proof_requirements", {1: ["readiness"]}
            ),
            "hub.security.runAsUser": lambda manifest: manifest["hub"][
                "security"
            ].__setitem__("runAsUser", "10000"),
            "hub.security.runAsNonRoot": lambda manifest: manifest["hub"][
                "security"
            ].__setitem__("runAsNonRoot", "true"),
            "evidence.bytes": lambda manifest: manifest["evidence_policy"][
                "retained_files"
            ]["rollout-before.tar"].__setitem__("bytes", "1024"),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                self.assert_rejects(
                    "baseline_manifest_bad_type",
                    manifest=manifest,
                )

    def test_bad_types_for_collections_rejected(self):
        cases = {
            "workloads": lambda manifest: manifest.__setitem__("workloads", "voice"),
            "containers": lambda manifest: manifest["workloads"][0].__setitem__(
                "containers", "voice"
            ),
            "pvc": lambda manifest: _with_pvc(manifest, "voice-pvc"),
            "proof_requirements.value": lambda manifest: manifest.__setitem__(
                "proof_requirements", {"chat-worker": "readiness"}
            ),
            "migration.jobs": lambda manifest: manifest["migration"].__setitem__(
                "jobs", "bot-migrate"
            ),
            "consumer_contract.streams_entry": lambda manifest: manifest[
                "consumer_contract"
            ]["streams_subjects_durables"].__setitem__(
                "voice-chat.v1", "chat-worker"
            ),
            "waivers": lambda manifest: manifest.__setitem__("waivers", "none"),
            "waivers.entry": lambda manifest: manifest.__setitem__(
                "waivers", ["not-a-mapping"]
            ),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                self.assert_rejects(
                    "baseline_manifest_bad_type",
                    manifest=manifest,
                )

    def test_empty_generated_and_marker_values_rejected(self):
        cases = {
            "verifier_version": ("generated_from", "verifier_version"),
            "marker.uid": ("marker", "uid"),
            "knownRolloutOperation": ("marker", "data", "knownRolloutOperation"),
            "generation": ("marker", "data", "generation"),
            "dataPVC": ("marker", "data", "dataPVC"),
        }
        for name, path in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                _set_path(manifest, path, "")
                self.assert_rejects(
                    "baseline_manifest_empty",
                    manifest=manifest,
                )

    def test_empty_workload_and_container_values_rejected(self):
        cases = {
            "workload.uid": ("workloads", 0, "uid"),
            "container.name": ("workloads", 0, "containers", 0, "name"),
            "container.image": ("workloads", 0, "containers", 0, "image"),
        }
        for name, path in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                _set_path(manifest, path, "")
                self.assert_rejects(
                    "baseline_manifest_empty",
                    manifest=manifest,
                )

        for field in ("name", "uid", "claimName"):
            with self.subTest(field=field):
                manifest = valid_manifest()
                _with_pvc(manifest, _pvc(**{field: ""}))
                self.assert_rejects(
                    "baseline_manifest_empty",
                    manifest=manifest,
                )

    def test_empty_roster_and_proof_values_rejected(self):
        for field in ("image_roster", "actor_roster", "leaf_roster"):
            with self.subTest(field=field):
                manifest = valid_manifest()
                manifest[field][0] = ""
                self.assert_rejects(
                    "baseline_manifest_empty",
                    manifest=manifest,
                )

        manifest = valid_manifest()
        manifest["proof_requirements"]["chat-worker"] = [""]
        self.assert_rejects(
            "baseline_manifest_empty",
            manifest=manifest,
        )

    def test_empty_migration_consumer_and_hub_values_rejected(self):
        cases = {
            "migration.database": ("migration", "databases", 0),
            "migration.job.name": ("migration", "jobs", 0, "name"),
            "migration.job.database": ("migration", "jobs", 0, "database"),
            "consumer_contract.additive_rule": (
                "consumer_contract",
                "additive_rule",
            ),
            "hub.name": ("hub", "name"),
            "hub.claim": ("hub", "claim"),
            "hub.pv": ("hub", "pv"),
        }
        for name, path in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                _set_path(manifest, path, "")
                self.assert_rejects(
                    "baseline_manifest_empty",
                    manifest=manifest,
                )

    def test_empty_waiver_and_review_values_rejected(self):
        for field in ("subject", "field_path", "signer"):
            with self.subTest(field=field):
                manifest = valid_manifest()
                waiver = valid_waiver()
                waiver[field] = ""
                _with_waiver(manifest, waiver)
                self.assert_rejects(
                    "baseline_manifest_empty",
                    manifest=manifest,
                )

        for field in ("reviewer", "evidence", "gis_provenance_ref"):
            with self.subTest(field=field):
                manifest = valid_manifest()
                manifest["review"][field] = ""
                self.assert_rejects(
                    "baseline_manifest_empty",
                    manifest=manifest,
                )

    def test_duplicate_workload_name_rejected(self):
        manifest = valid_manifest()
        manifest["workloads"][1]["name"] = manifest["workloads"][0]["name"]
        self.assert_rejects(
            "baseline_manifest_duplicate_name",
            manifest=manifest,
        )

    def test_duplicate_container_name_rejected(self):
        manifest = valid_manifest()
        manifest["workloads"][0]["containers"].append(
            copy.deepcopy(manifest["workloads"][0]["containers"][0])
        )
        self.assert_rejects(
            "baseline_manifest_duplicate_name",
            manifest=manifest,
        )

    def test_duplicate_roster_entry_rejected(self):
        for field in ("image_roster", "actor_roster", "leaf_roster"):
            with self.subTest(field=field):
                manifest = valid_manifest()
                manifest[field].append(manifest[field][0])
                self.assert_rejects(
                    "baseline_manifest_duplicate_entry",
                    manifest=manifest,
                )

    def test_duplicate_migration_database_rejected(self):
        manifest = valid_manifest()
        manifest["migration"]["databases"][1] = manifest["migration"]["databases"][0]
        self.assert_rejects(
            "baseline_manifest_duplicate_entry",
            manifest=manifest,
        )

    def test_empty_workloads_rejected(self):
        manifest = valid_manifest()
        manifest["workloads"] = []
        self.assert_rejects(
            "baseline_manifest_empty",
            manifest=manifest,
        )

    def test_empty_containers_rejected(self):
        manifest = valid_manifest()
        manifest["workloads"][0]["containers"] = []
        self.assert_rejects(
            "baseline_manifest_empty",
            manifest=manifest,
        )

    def test_empty_rosters_rejected(self):
        for field in ("image_roster", "actor_roster", "leaf_roster"):
            with self.subTest(field=field):
                manifest = valid_manifest()
                manifest[field] = []
                self.assert_rejects(
                    "baseline_manifest_empty",
                    manifest=manifest,
                )

    def test_empty_migration_databases_rejected(self):
        manifest = valid_manifest()
        manifest["migration"]["databases"] = []
        self.assert_rejects(
            "baseline_manifest_empty",
            manifest=manifest,
        )

    def test_empty_streams_subjects_durables_rejected(self):
        manifest = valid_manifest()
        manifest["consumer_contract"]["streams_subjects_durables"] = {}
        self.assert_rejects(
            "baseline_manifest_empty",
            manifest=manifest,
        )

    def test_invalid_workload_name_rejected(self):
        for name in ("Voice-Chat", "-voice", "voice-", "voice_chat"):
            with self.subTest(name=name):
                manifest = valid_manifest()
                manifest["workloads"][0]["name"] = name
                self.assert_rejects(
                    "baseline_manifest_bad_type",
                    manifest=manifest,
                )

    def test_pvc_must_be_null_or_object(self):
        manifest = valid_manifest()
        _with_pvc(manifest, "voice-pvc")
        self.assert_rejects(
            "baseline_manifest_bad_type",
            manifest=manifest,
        )

    def test_well_formed_waiver_round_trips(self):
        manifest = valid_manifest()
        _with_waiver(manifest, valid_waiver())
        self.assertEqual(manifest, self._load_manifest(manifest))

    def test_optional_empty_collections_accepted(self):
        cases = {
            "proof_requirements": lambda manifest: manifest.__setitem__(
                "proof_requirements", {}
            ),
            "proof_requirements.entry": lambda manifest: manifest.__setitem__(
                "proof_requirements", {"chat-worker": []}
            ),
            "migration.jobs": lambda manifest: manifest["migration"].__setitem__(
                "jobs", []
            ),
            "evidence_policy.retained_files": lambda manifest: manifest[
                "evidence_policy"
            ].__setitem__("retained_files", {}),
            "consumer_contract.streams_inner": lambda manifest: manifest[
                "consumer_contract"
            ]["streams_subjects_durables"].__setitem__("voice-chat.v1", {}),
        }
        for name, mutate in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                mutate(manifest)
                self.assertEqual(manifest, self._load_manifest(manifest))

    def test_enum_choices_accepted(self):
        for kind in ("Deployment", "StatefulSet", "DaemonSet"):
            with self.subTest(kind=kind):
                manifest = valid_manifest()
                manifest["workloads"][0]["kind"] = kind
                self.assertEqual(manifest, self._load_manifest(manifest))

        for workload_class in ("cohort", "successor", "infra", "ignored"):
            with self.subTest(workload_class=workload_class):
                manifest = valid_manifest()
                manifest["workloads"][0]["class"] = workload_class
                self.assertEqual(manifest, self._load_manifest(manifest))

        for policy in ("OnRootMismatch", "Always", "WaitForFirstConsumer"):
            with self.subTest(policy=policy):
                manifest = valid_manifest()
                manifest["hub"]["security"]["fsGroupChangePolicy"] = policy
                self.assertEqual(manifest, self._load_manifest(manifest))

        manifest = valid_manifest()
        manifest["hub"]["security"]["runAsNonRoot"] = False
        self.assertEqual(manifest, self._load_manifest(manifest))

    def test_integer_lower_bound_zero_accepted(self):
        cases = {
            "ceremony_replicas": (
                "workloads", 0, "lifecycle", "ceremony_replicas"),
            "steady_replicas": (
                "workloads", 0, "lifecycle", "steady_replicas"),
            "fsGroup": ("hub", "security", "fsGroup"),
            "runAsUser": ("hub", "security", "runAsUser"),
            "runAsGroup": ("hub", "security", "runAsGroup"),
            "evidence.bytes": (
                "evidence_policy", "retained_files", "rollout-before.tar",
                "bytes"),
        }
        for name, path in cases.items():
            with self.subTest(case=name):
                manifest = valid_manifest()
                _set_path(manifest, path, 0)
                self.assertEqual(manifest, self._load_manifest(manifest))

    def test_unsafe_evidence_path_rejected(self):
        names = (
            "rollout/before.tar",
            "rollout\\before.tar",
            "../escape.tar",
            "/etc/passwd",
        )
        for name in names:
            with self.subTest(name=name):
                manifest = valid_manifest()
                manifest["evidence_policy"]["retained_files"] = {
                    name: {"sha256": "d" * 64, "bytes": 1024}
                }
                self.assert_rejects(
                    "baseline_manifest_unsafe_path",
                    manifest=manifest,
                )

    def test_non_string_review_field_rejected(self):
        manifest = valid_manifest()
        manifest["review"]["reviewer"] = 1
        self.assert_rejects(
            "baseline_manifest_bad_type",
            manifest=manifest,
        )


if __name__ == "__main__":
    unittest.main()
