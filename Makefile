# Container images (pin for CI-like reproducibility; bump with README toolchain table)
# Keep GOLANGCI_LINT_MOD in sync with go install version in .github/workflows/ci.yml (job golangci).
# Sync host test targets with .github/workflows/ci.yml (job local-ci-parity, tier 3).
BUF_IMAGE ?= bufbuild/buf:1.50.0
GO_IMAGE ?= golang:1.26-bookworm
MAVEN_IMAGE ?= maven:3.9.11-eclipse-temurin-25
GOLANGCI_LINT_MOD ?= github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.6.1
GOLANGCI_LINT ?= golangci-lint
GO_TEST_FLAGS ?= ./...
GO_TEST_SHORT_FLAGS ?= -short ./...
export PATH := $(shell go env GOPATH)/bin:$(PATH)
ROOT := $(CURDIR)

ifeq ($(OS),Windows_NT)
BASH ?= "C:/Program Files/Git/bin/bash.exe"
GO_TEST_RUN = set CGO_ENABLED=0&& go test -mod=readonly $(GO_TEST_FLAGS)
GO_TEST_SHORT_RUN = set CGO_ENABLED=0&& go test -mod=readonly $(GO_TEST_SHORT_FLAGS)
# cmd.exe cannot run a sh-style VAR=value prefix; set the env with cmd's set (see GO_TEST_RUN).
COMPOSE_APP_UP_RUN = set COMPOSE_PARALLEL_LIMIT=4&& docker compose --profile app up -d --build
# Host gcc is often missing on Windows; run -race in Docker (parity with Linux CI).
GATEWAY_RACE_RUN = docker run --rm -v "$(ROOT):/workspace" -w /workspace/src/backend/gateway $(GO_IMAGE) \
	bash -c "apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq libopus-dev libopusfile-dev libsoxr-dev pkg-config >/dev/null 2>&1 && CGO_ENABLED=1 go test -mod=readonly -race $(GO_TEST_FLAGS)"
else
BASH ?= bash
GO_TEST_RUN = CGO_ENABLED=0 go test -mod=readonly $(GO_TEST_FLAGS)
GO_TEST_SHORT_RUN = CGO_ENABLED=0 go test -mod=readonly $(GO_TEST_SHORT_FLAGS)
GATEWAY_RACE_RUN = CGO_ENABLED=1 go test -mod=readonly -race $(GO_TEST_FLAGS)
COMPOSE_APP_UP_RUN = COMPOSE_PARALLEL_LIMIT=4 docker compose --profile app up -d --build
endif
GO_SERVICES := analytics bot chat controlledgame federation file gameintegration gateway matchmaking messaging moderation notification realtime role search social space story subscription user voice
# Dockerfiles with context=src/backend (sync scripts/ci/backend-docker-context.txt and ci.yml dockerctx).
GO_SERVICES_BACKEND_CONTEXT := gateway realtime chat messaging user social voice file role space bot matchmaking moderation notification search story subscription analytics federation gameintegration controlledgame
GO_MODULES_LINT := pkg $(GO_SERVICES)
GO_TEST_TARGETS := $(GO_SERVICES:%=go-test-%)
GO_TEST_SHORT_TARGETS := $(GO_SERVICES:%=go-test-short-%)
GO_IMAGE_TARGETS := $(GO_SERVICES:%=go-image-%)

.PHONY: buf-lint buf-format buf-breaking buf-generate buf-generate-dart buf-dart-check buf-go-pb-check check-auth-proto-sync r23-contract-ci r23-p2-generated-parity sync-pb-from-gen buf-generate-all compose-up compose-app-up compose-down compose-logs-collect compose-observability-up \
	compose-migrate-all compose-migrate-e2e compose-migrate-bot compose-migrate-story compose-migrate-voice compose-e2e-smoke compose-e2e-live compose-e2e-full compose-e2e-voice-live compose-file-attachment-restart-proof compose-a1-multi-account-proof compose-a1-flutter-profile-handoff \
	build-all build-all-breaking check-toolchain compose-config-ci buf-ci backend-test-ci backend-test-ci-short backend-image-ci \
	gateway-test-ci gateway-image-ci go-test-pkg go-mod-tidy-all go-mod-resolve-all auth-test-ci auth-image-ci buf-breaking-ci \
	golangci-ci gateway-test-race-ci design-tokens-check penpot-tokens-export penpot-tokens-export-check flutter-ui-color-gate flutter-ci flutter-windows-prefetch-sqlite3 flutter-linux-prefetch-sqlite3 prekey-golden-check coverage-report testcontainers-prune buf-generate-ci-local-template-check \
	staging-matrix-test go-matrix-test verify-required-jobs-test image-catalog-drift-check e2e-manifest-helper-test rollout-app-tier-order-test staging-kubectl-configmap-test staging-app-secrets-test ci-script-tests generate-staging-services a11y-web-axe contrast-tokens-check complete-match-pki-test

ifeq ($(OS),Windows_NT)
GAME_INTEGRATION_BOOTSTRAP_RUN = set CGO_ENABLED=0&& go test -run "^TestGameIntegrationCleanBootstrapUsesOwnerAndSeparateOperatorAPIs$$" -count=1 ./internal/httpapi
FEDERATION_Q11_ACCEPTANCE_RUN = set CGO_ENABLED=0&& go test -run "^TestQ11FederationCleanStartAuthorityAPIs$$" -count=1 .
else
GAME_INTEGRATION_BOOTSTRAP_RUN = go test -run "^TestGameIntegrationCleanBootstrapUsesOwnerAndSeparateOperatorAPIs$$" -count=1 ./internal/httpapi
FEDERATION_Q11_ACCEPTANCE_RUN = go test -run "^TestQ11FederationCleanStartAuthorityAPIs$$" -count=1 .
endif

.PHONY: game-integration-bootstrap-acceptance
game-integration-bootstrap-acceptance:
	cd "$(ROOT)/src/backend/gameintegration" && $(GAME_INTEGRATION_BOOTSTRAP_RUN)

.PHONY: game-integrations-q11-acceptance
game-integrations-q11-acceptance: game-integration-bootstrap-acceptance
	cd "$(ROOT)/src/backend/federation" && $(FEDERATION_Q11_ACCEPTANCE_RUN)

.PHONY: sdk-protocol-client-acceptance
sdk-protocol-client-acceptance:
	cd "$(ROOT)/tests/sdk-protocol-client" && go test ./...

buf-lint:
	buf lint

buf-format:
	buf format -w .

# Requires fetch-depth 0 and master ref (CI); locally: against origin/master if present
buf-breaking:
	buf breaking protos --against ".git#branch=master,subdir=protos"

# Go: scratch output under gen/ (gitignored). Sync into src/backend/*/pb: make sync-pb-from-gen — see docs/REPOSITORIES.md.
buf-generate:
	buf generate --template buf.gen.local-go.yaml

sync-pb-from-gen:
	$(BASH) "$(ROOT)/scripts/dev/sync-pb-from-gen.sh"

# buf-generate + sync committed pb/ trees (proto-change workflow).
buf-generate-all: buf-generate sync-pb-from-gen

# Remote BSR plugins (requires network). Output: gen/go (gitignored).
buf-generate-bsr:
	buf generate

# Dart: committed stubs under src/frontend/lib/gen (scripts/ci/buf-generate-dart.sh).
buf-generate-dart:
	$(BASH) "$(ROOT)/scripts/ci/buf-generate-dart.sh"

# CI / pre-PR: regenerate Dart stubs and fail if src/frontend/lib/gen drifts from protos/.
buf-dart-check:
	$(BASH) "$(ROOT)/scripts/ci/buf-generate-dart.sh"
	@git diff --exit-code -- src/frontend/lib/gen || (echo "Run make buf-generate-dart and commit src/frontend/lib/gen" >&2; exit 1)

# CI / pre-PR: regenerate Go pb/ trees and fail if src/backend/*/pb drifts from protos/.
buf-go-pb-check:
	$(BASH) "$(ROOT)/scripts/ci/buf-go-pb-check.sh"

# CI: Auth Maven proto copy must stay wire-equivalent to protos/voice/auth/v1/auth.proto.
check-auth-proto-sync:
	$(BASH) "$(ROOT)/scripts/ci/check-auth-proto-sync.sh"

# R23/P1 descriptor, deterministic-vector, negative-exposure, and generated-target contract oracle.
r23-contract-ci:
	cd "$(ROOT)/protos/voice/r23_contract_test" && go test -count=1 -v ./...

# R23/P2 atomic generated-output acceptance. Existing generators remain the source of truth.
r23-p2-generated-parity: r23-contract-ci buf-go-pb-check check-auth-proto-sync buf-dart-check $(FLUTTER_SQLITE_PREFETCH)
	cd "$(ROOT)/src/backend/auth" && mvn -B -DskipTests compile
	$(BASH) -c 'cd "$(ROOT)/protos/voice/r23_contract_test" && R23_CHECK_UNCOMMITTED_JAVA=1 go test -run "^(TestR23GeneratedTargets|TestR23GeneratedRuntimeConsumers)$$" -count=1 -v'
	$(BASH) -c 'set -e; for module in $(GO_SERVICES); do (cd "$(ROOT)/src/backend/$$module" && go test -run "^$$" ./...); done'
	cd "$(ROOT)/src/frontend" && flutter analyze lib/gen
	cd "$(ROOT)/src/frontend" && flutter test test/spaces_client_tree_test.dart test/shared_media_client_test.dart test/realtime_protocol_test.dart

compose-up:
	docker compose up -d

compose-app-up:
	$(COMPOSE_APP_UP_RUN)

# golang-migrate on Compose Postgres (network auto-detected). auth_db: Flyway on Auth boot by default — see migrations README.
compose-migrate-all:
	$(BASH) "$(ROOT)/scripts/dev/compose-migrate-all.sh" all

compose-migrate-e2e:
	$(BASH) "$(ROOT)/scripts/dev/compose-migrate-all.sh" e2e

compose-migrate-bot:
	$(BASH) "$(ROOT)/scripts/dev/compose-migrate-all.sh" bot

compose-migrate-story:
	$(BASH) "$(ROOT)/scripts/dev/compose-migrate-all.sh" story

compose-migrate-voice:
	$(BASH) "$(ROOT)/scripts/dev/compose-migrate-all.sh" voice

compose-down:
	docker compose down

ifeq ($(OS),Windows_NT)
COMPOSE_LOGS_COLLECT = powershell -NoProfile -ExecutionPolicy Bypass -File "$(ROOT)/scripts/dev/collect-compose-logs.ps1"
else
COMPOSE_LOGS_COLLECT = $(BASH) "$(ROOT)/scripts/dev/collect-compose-logs.sh"
endif

compose-logs-collect:
	$(COMPOSE_LOGS_COLLECT)

# App stack + observability profile (Prometheus, Grafana, Loki, Promtail). Independent of compose-logs-collect.
compose-observability-up:
	COMPOSE_PARALLEL_LIMIT=4 docker compose --profile app --profile observability up -d --build

# Feature smoke E2E (one test per product area; same as CI compose-e2e on master).
compose-e2e-smoke:
	$(BASH) "$(ROOT)/scripts/ci/compose-e2e-smoke.sh"

# Opt-in compose E2E full coverage (all live tests; see .github/ci/e2e-features.yml).
compose-e2e-live:
	$(BASH) "$(ROOT)/scripts/ci/compose-e2e-live.sh"

compose-e2e-full: compose-e2e-live

compose-e2e-voice-live: compose-e2e-full

# A1 durability proof has its own compose project and must not attach to the
# generic developer stack used by compose-e2e-live.
compose-file-attachment-restart-proof:
	$(BASH) "$(ROOT)/scripts/ci/compose-file-attachment-restart-proof.sh"

# A1 multi-account proof has its own compose project and manifest-selected Go tests.
compose-a1-multi-account-proof:
	$(BASH) "$(ROOT)/scripts/ci/compose-a1-multi-account-proof.sh"

# T-055 Flutter profile handoff has its own Compose project and manifest-selected live test.
compose-a1-flutter-profile-handoff:
	$(BASH) "$(ROOT)/scripts/ci/compose-a1-flutter-profile-handoff.sh"

# --- CI parity: host Go/Maven/golangci (tests need Docker socket for testcontainers); Docker for buf/compose/images ---

check-toolchain:
	$(BASH) "$(ROOT)/scripts/ci/check-toolchain.sh"

compose-config-ci:
	docker compose config --quiet
	docker compose config --format json | docker run --rm -i -v "$(ROOT):/w" ghcr.io/jqlang/jq:1.7 -e -f /w/scripts/ci/compose-nats-jetstream.jq

buf-ci:
	docker run --rm --entrypoint sh -v "$(ROOT):/workspace" -w /workspace $(BUF_IMAGE) \
		-c "buf lint && buf format -d --exit-code"

backend-test-ci: go-mod-resolve-all go-test-pkg $(GO_TEST_TARGETS) auth-test-ci

backend-test-ci-short: go-mod-resolve-all go-test-pkg $(GO_TEST_SHORT_TARGETS) auth-test-ci

go-mod-resolve-all:
	$(BASH) -c 'set -e; for m in $(GO_MODULES_LINT); do \
		echo "== resolve $$m without module writes =="; \
		(cd src/backend/$$m && go list -mod=readonly -test ./... >/dev/null); \
	done'

go-mod-tidy-all:
	$(BASH) -c 'for m in $(GO_MODULES_LINT); do \
		echo "== go mod tidy $$m =="; \
		(cd src/backend/$$m && go mod tidy); \
	done'

backend-image-ci: $(GO_IMAGE_TARGETS) auth-image-ci

# Refuse unscoped Testcontainers cleanup on shared Docker hosts.
testcontainers-prune:
	$(BASH) "$(ROOT)/scripts/ci/testcontainers-prune.sh"

go-test-pkg:
	cd "$(ROOT)/src/backend/pkg" && $(GO_TEST_RUN)

go-test-%:
	cd "$(ROOT)/src/backend/$*" && $(GO_TEST_RUN)

go-test-short-%:
	cd "$(ROOT)/src/backend/$*" && $(GO_TEST_SHORT_RUN)

go-image-%:
	docker build -f src/backend/$*/Dockerfile -t voice-$*:local $(if $(filter $*,$(GO_SERVICES_BACKEND_CONTEXT)),src/backend,src/backend/$*)

gateway-test-ci: go-test-gateway

gateway-image-ci:
	docker build -f src/backend/gateway/Dockerfile -t voice-gateway:local src/backend

auth-test-ci:
	cd "$(ROOT)/src/backend/auth" && mvn -B test
	$(BASH) "$(ROOT)/scripts/ci/check-auth-testcontainers-reports.sh" "$(ROOT)/src/backend/auth/target/surefire-reports"
	$(BASH) "$(ROOT)/scripts/ci/check-auth-testcontainers-reports_test.sh"

auth-image-ci:
	docker build -f src/backend/auth/Dockerfile -t voice-auth:local .

golangci-ci:
	$(BASH) "$(ROOT)/scripts/ci/golangci-ci.sh" "$(ROOT)"

gateway-test-race-ci:
	cd "$(ROOT)/src/backend/gateway" && $(GATEWAY_RACE_RUN)

# Full local CI (parity with .github/workflows/ci.yml): check-toolchain, compose+buf in Docker,
# host go test/mvn/golangci (testcontainers need host Docker), and images.
# Requires Go 1.26, Docker daemon, Maven/Java on PATH. Flutter: make flutter-ci
build-all: check-toolchain compose-config-ci buf-ci backend-test-ci golangci-ci gateway-test-race-ci backend-image-ci

design-tokens-check:
	$(BASH) "$(ROOT)/scripts/design/design-tokens-check.sh"

penpot-tokens-export:
	python3 "$(ROOT)/scripts/design/voice-tokens-to-penpot.py"

penpot-tokens-export-check: penpot-tokens-export
	python3 "$(ROOT)/scripts/design/voice-tokens-to-penpot_test.py"

contrast-tokens-check:
	$(BASH) "$(ROOT)/scripts/design/contrast-tokens-check.sh"

# Axe WCAG A/AA on web landmark fixture (docs/features/accessibility.md; A11Y-03).
a11y-web-axe:
	$(BASH) "$(ROOT)/scripts/ci/a11y-web-axe.sh"

flutter-ui-color-gate:
	$(BASH) "$(ROOT)/scripts/design/flutter-ui-color-gate.sh"

# Host Flutter SDK (parity with job `flutter` in .github/workflows/ci.yml).
ifeq ($(OS),Windows_NT)
flutter-windows-prefetch-sqlite3:
	powershell -NoProfile -ExecutionPolicy Bypass -File "$(ROOT)/scripts/ci/flutter-windows-prefetch-sqlite3.ps1"
flutter-linux-prefetch-sqlite3:
	@true
FLUTTER_SQLITE_PREFETCH := flutter-windows-prefetch-sqlite3
else
flutter-windows-prefetch-sqlite3:
	@true
flutter-linux-prefetch-sqlite3:
	$(BASH) "$(ROOT)/scripts/ci/flutter-linux-prefetch-sqlite3.sh"
FLUTTER_SQLITE_PREFETCH := flutter-linux-prefetch-sqlite3
endif

prekey-golden-check: $(FLUTTER_SQLITE_PREFETCH)
	cd $(ROOT)/src/frontend && flutter test test/tools/prekey_golden_drift_test.dart

flutter-ci: design-tokens-check contrast-tokens-check flutter-ui-color-gate buf-dart-check prekey-golden-check a11y-web-axe
	cd $(ROOT)/src/frontend && flutter pub get && flutter analyze --no-fatal-infos && flutter test

# Go (-coverprofile), Auth (JaCoCo), Flutter (lcov). Writes .local/coverage/summary.txt
coverage-report:
	$(BASH) "$(ROOT)/scripts/ci/coverage-report.sh" "$(ROOT)"

buf-breaking-ci:
	docker run --rm --entrypoint sh -v "$(ROOT):/workspace" -w /workspace $(BUF_IMAGE) \
		-c "buf breaking protos --against '.git#branch=master,subdir=protos'"

buf-generate-ci:
	# Smoke: buf generate to gen/go (gitignored); no committed pb drift check.
	docker run --rm --entrypoint sh -v "$(ROOT):/workspace" -w /workspace $(BUF_IMAGE) \
		-c "buf generate --template buf.gen.local-go.yaml"

buf-generate-ci-local-template-check:
	$(BASH) "$(ROOT)/scripts/ci/buf-generate-ci-local-template_test.sh"

staging-matrix-test:
	$(BASH) "$(ROOT)/scripts/ci/resolve-staging-matrix_test.sh"

go-matrix-test:
	$(BASH) "$(ROOT)/scripts/ci/resolve-go-matrix_test.sh"

verify-required-jobs-test:
	$(BASH) "$(ROOT)/.github/ci/verify-required-jobs_test.sh"
	python3 "$(ROOT)/.github/ci/selected-acceptance-gate_test.py"

image-catalog-drift-check:
	$(BASH) "$(ROOT)/scripts/ci/check-image-catalog-drift.sh"

CI_SCRIPT_SHARDS := policy runtime staging proofs
.PHONY: ci-script-tests-pr $(CI_SCRIPT_SHARDS:%=ci-script-tests-%)
# The full local suite retains historical audit by default. PR parity opts into
# current-tree validation; CI executes the same four disjoint targets in parallel.
ci-script-tests: ci-script-tests-policy ci-script-tests-runtime ci-script-tests-staging ci-script-tests-proofs voice-db-runtime-provisioning-contract-test
ci-script-tests-pr: export VOICE_CONTRACT_PROFILE := current
ci-script-tests-pr: ci-script-tests
ci-script-tests-policy: release-policy-wiring-test staging-matrix-test go-matrix-test verify-required-jobs-test buf-generate-ci-local-template-check image-catalog-drift-check
	python3 "$(ROOT)/scripts/dev/auth_flyway_upgrade_qualification_test.py"
	python3 "$(ROOT)/scripts/dev/auth_flyway_upgrade_qualification_cohort_test.py"
	python3 "$(ROOT)/scripts/dev/auth_flyway_upgrade_qualification_journal_test.py"
	python3 "$(ROOT)/scripts/dev/auth_live_migration_phase_test.py"
	python3 "$(ROOT)/scripts/dev/auth_live_migration_phase_eligibility_test.py"
	python3 "$(ROOT)/scripts/dev/auth_live_migration_phase_c2_journal_test.py"
	python3 "$(ROOT)/scripts/dev/auth_live_migration_phase_cut_test.py"
	python3 "$(ROOT)/scripts/ci/full_application_request_test.py"
	python3 "$(ROOT)/scripts/ci/current-diff-contract_test.py"
	python3 "$(ROOT)/scripts/ci/affected_check_plan_test.py"
	python3 "$(ROOT)/scripts/ci/full_validation_gate_test.py"
	python3 "$(ROOT)/scripts/ci/voice_history_baseline_test.py"
	python3 "$(ROOT)/scripts/ci/auth_candidate_classpath_test.py"
	python3 "$(ROOT)/scripts/ci/check_go_modules_clean_test.py"
	python3 "$(ROOT)/scripts/ci/local_source_snapshot_test.py"
	python3 "$(ROOT)/scripts/ci/flutter_test_events_test.py"
	python3 "$(ROOT)/scripts/ci/local_flutter_execution_test.py"
	python3 "$(ROOT)/scripts/ci/local_process_supervision_test.py"
	python3 "$(ROOT)/scripts/ci/local_go_execution_test.py"
	python3 "$(ROOT)/scripts/ci/local_chat_private_test.py"
	python3 "$(ROOT)/scripts/ci/local_chat_orchestration_test.py"
	python3 "$(ROOT)/scripts/ci/local_auth_private_test.py"
	python3 "$(ROOT)/scripts/ci/local_go_dependencies_test.py"
	python3 "$(ROOT)/scripts/ci/local_go_verify_test.py"
	python3 "$(ROOT)/scripts/ci/local_go_plan_test.py"
	python3 "$(ROOT)/scripts/ci/local_preflight_test.py"
	python3 "$(ROOT)/scripts/ci/local_ci_routing_test.py"
	python3 "$(ROOT)/scripts/ci/local_ci_matrix_inventory_test.py"
	python3 "$(ROOT)/scripts/ci/local_ci_proofs_component_test.py"
	python3 "$(ROOT)/scripts/ci/local_ci_proofs_scheduler_test.py"
	python3 "$(ROOT)/scripts/ci/local_ci_staging_dispatch_test.py"
	python3 "$(ROOT)/scripts/ci/local_ci_staging_network_test.py"
	python3 "$(ROOT)/scripts/ci/local_ci_staging_request_test.py"
	python3 "$(ROOT)/scripts/ci/local_ci_staging_worker_test.py"
	python3 "$(ROOT)/scripts/ci/local_ci_staging_execution_test.py"
	python3 "$(ROOT)/scripts/ci/local_preflight_staging_test.py"
	python3 "$(ROOT)/scripts/ci/local_nats_hosted_diagnostic_test.py"
	python3 "$(ROOT)/scripts/ci/local_staging_owned_tmp_test.py"
	python3 "$(ROOT)/scripts/ci/local_current_diff_test.py"
	python3 "$(ROOT)/scripts/ci/local_proto_execution_test.py"
	python3 "$(ROOT)/scripts/ci/local_private_git_test.py"
	python3 "$(ROOT)/scripts/ci/local_rootless_profile_test.py"
	python3 "$(ROOT)/scripts/ci/local_image_archive_test.py"
	python3 "$(ROOT)/scripts/ci/local_docker_scheduled_test.py"
	python3 "$(ROOT)/scripts/ci/go_integration_receipts_test.py"
	python3 "$(ROOT)/scripts/ci/space_native_clock_proof_test.py"
	python3 "$(ROOT)/scripts/ci/space_over100_proof_test.py"
	python3 "$(ROOT)/scripts/ci/verify_go_verbose_test.py"
	python3 "$(ROOT)/scripts/ci/t31-session-event-compose-bootstrap_test.py"
	python3 "$(ROOT)/scripts/ci/fast-gate-routing_test.py"
	$(BASH) "$(ROOT)/scripts/ci/testcontainers-prune_test.sh"
	python3 "$(ROOT)/scripts/ci/local_heavy_slots_test.py"
	python3 "$(ROOT)/scripts/ci/local_compose_audit_test.py"
	python3 "$(ROOT)/scripts/ci/local_compose_private_test.py"
	python3 "$(ROOT)/scripts/ci/local_compose_bridge_test.py"
	python3 "$(ROOT)/scripts/ci/local_docker_owned_test.py"
	python3 "$(ROOT)/scripts/ci/story-media-cohort-chain-ci_test.py"
	python3 "$(ROOT)/scripts/ci/gate-latency_test.py"
	$(BASH) "$(ROOT)/scripts/ci/ci-script-tests-reachability_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/check-auth-testcontainers-reports_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/check-auth-proto-sync_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/minio-mc-image-ci-contract_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/minio-compose-image-override-contract_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/staging-minio-bucket-job-lifecycle-contract_test.sh"
	python3 "$(ROOT)/scripts/ci/local_auth_full_test.py"
	python3 "$(ROOT)/scripts/ci/local_auth_full_orchestration_test.py"
	python3 "$(ROOT)/scripts/ci/local_go_full_integration_test.py"
	python3 "$(ROOT)/scripts/ci/local_chat_full_integration_test.py"
	python3 "$(ROOT)/scripts/ci/local_golangci_execution_test.py"
	python3 "$(ROOT)/scripts/ci/local_go_multi_dependencies_test.py"
	python3 "$(ROOT)/scripts/ci/local_overlay_execution_test.py"
	python3 "$(ROOT)/scripts/ci/space_large34_proof_test.py"
	python3 "$(ROOT)/scripts/ci/local_bounded_source_test.py"

ci-script-tests-runtime: voice-db-runtime-provisioning-fast-test a4-disposable-recovery-harness-test phase0-fixture-test matchmaking-source-authority-test complete-match-pki-test
	$(BASH) "$(ROOT)/scripts/ci/story-media-cohort-chain.sh"
	python3 -m unittest discover -s "$(ROOT)/scripts/release" -p capability_manifest_test.py
	python3 -m unittest discover -s "$(ROOT)/scripts/release" -p client_compatibility_test.py
	python3 -m unittest discover -s "$(ROOT)/scripts/release" -p a4_rollout_evidence_test.py
	python3 "$(ROOT)/src/frontend/docker/version_web_assets_test.py"
	python3 "$(ROOT)/src/frontend/docker/runtime_config_deployment_test.py"
	python3 "$(ROOT)/scripts/prod/verify_prod_images_test.py"
	python3 "$(ROOT)/docker/postgres/compose-realtime-migrations_test.py"
	python3 "$(ROOT)/scripts/staging/notification-presence-contract_test.py"
	$(BASH) "$(ROOT)/scripts/ci/prod-clickhouse-init_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/prod-smoke_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/prod-user-space-rollout_test.sh"


ci-script-tests-staging: rollout-app-tier-order-test staging-kubectl-configmap-test staging-app-secrets-test staging-observability-test nats-leaf-topology-invariants-test staging-source-acquisition-workflow-test nats-rollout-preservation-test
	$(BASH) "$(ROOT)/scripts/staging/nats-bootstrap-policy_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/nats-generation-contract_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/restore-nats-generation_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/nats-root-rotation-contract_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/nats-live-acl-proof-contract_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/nats-root-diagnostics-contract_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/nats-legacy-recovery-contract_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/nats-jwt-rollout-contract-test.sh"
	$(BASH) "$(ROOT)/scripts/ci/nats-jwt-leaf-hosted-proof.sh"
	$(BASH) "$(ROOT)/scripts/ci/nats-canonical-acl-hosted-proof.sh"
	python3 "$(ROOT)/scripts/staging/public-storage-ingress_test.py"
	$(BASH) "$(ROOT)/scripts/staging/setup-github-runner_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/nats-search-jetstream-workflow-contract_test.sh"

ci-script-tests-proofs: e2e-manifest-helper-test
	$(BASH) "$(ROOT)/scripts/ci/e2e-manifest_test.sh"
	python3 "$(ROOT)/scripts/ci/e2e_manifest_test.py"
	$(BASH) "$(ROOT)/scripts/ci/compose-fcm-diagnostic-lib-test.sh"
	$(BASH) "$(ROOT)/scripts/ci/compose-e2e-smoke_test.sh"
	python3 "$(ROOT)/scripts/ci/space_media_admission_diagnostics_test.py"
	python3 "$(ROOT)/scripts/ci/auth_session_floor_diagnostics_test.py"

	$(BASH) "$(ROOT)/scripts/ci/compose-e2e-live_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/compose-nats-jetstream-check_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/compose-a1-multi-account-proof_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/compose-a1-flutter-profile-handoff_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/compose-file-attachment-restart-proof_test.sh"
	python3 "$(ROOT)/scripts/staging/rollout-user-space-tier_test.py"
	$(BASH) "$(ROOT)/scripts/ci/a1-attachment-restart-ci-reachability_test.sh"
	$(BASH) "$(ROOT)/scripts/ci/a1-flutter-profile-handoff-ci-reachability_test.sh"

ci-script-tests: export PYTHONDONTWRITEBYTECODE := 1
$(CI_SCRIPT_SHARDS:%=ci-script-tests-%): export PYTHONDONTWRITEBYTECODE := 1

.PHONY: release-policy-wiring-test
release-policy-wiring-test:
	python3 "$(ROOT)/scripts/release-policy-wiring_test.py"

e2e-manifest-helper-test:
	$(BASH) "$(ROOT)/scripts/ci/e2e-manifest_helper_test.sh"

.PHONY: nats-rollout-preservation-test
nats-rollout-preservation-test:
	$(BASH) "$(ROOT)/scripts/ci/nats-rollout-preservation_test.sh"

nats-leaf-topology-invariants-test:
	$(BASH) "$(ROOT)/scripts/ci/nats-leaf-topology-invariants-test_test.sh"
	python3 "$(ROOT)/scripts/staging/nats-search-probe-workflow_test.py"

.PHONY: matchmaking-source-authority-test
matchmaking-source-authority-test:
	python3 "$(ROOT)/scripts/dev/matchmaking_source_authority_test.py"
	python3 "$(ROOT)/scripts/dev/matchmaking_source_authority_workflow_test.py"

.PHONY: complete-match-pki-test
complete-match-pki-test:
	python3 "$(ROOT)/scripts/dev/complete_match_pki_test.py"

.PHONY: staging-source-acquisition-workflow-test
staging-source-acquisition-workflow-test:
	$(BASH) "$(ROOT)/scripts/staging/staging-source-acquisition-workflow_test.sh"

rollout-app-tier-order-test:
	$(BASH) "$(ROOT)/scripts/ci/rollout-app-tier-order_test.sh"

staging-kubectl-configmap-test:
	$(BASH) "$(ROOT)/scripts/staging/lib/kubectl-configmap_test.sh"

staging-app-secrets-test:
	python3 "$(ROOT)/scripts/staging/staging-resend-preflight-workflow_test.py"
	$(BASH) "$(ROOT)/scripts/staging/preflight-resend-key_test.sh"
	python3 "$(ROOT)/scripts/staging/check-resend-key_test.py"
	$(BASH) "$(ROOT)/scripts/staging/app-secret-merge_test.sh"
	python3 "$(ROOT)/scripts/staging/mail-only-patch_test.py"
	$(BASH) "$(ROOT)/scripts/staging/mail-only-resend_test.sh"
	python3 "$(ROOT)/scripts/staging/minio-app-env-contract_test.py"
	$(BASH) "$(ROOT)/scripts/staging/ensure-app-secrets_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/ensure-app-secrets-dry-run_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/ensure-minio-credentials_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/restore-principal-secrets_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/restore-nats-secrets_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/ensure-user-search-projection-secret_test.sh"

.PHONY: voice-db-runtime-provisioning-contract-test voice-db-runtime-provisioning-fast-test
voice-db-runtime-provisioning-contract-test: voice-db-runtime-provisioning-fast-test
	python3 "$(ROOT)/scripts/ci/f13_exact_j_historical_red_test.py"

voice-db-runtime-provisioning-fast-test:
	$(BASH) "$(ROOT)/scripts/ci/voice-r22-runtime-scope_test.sh"
	python3 "$(ROOT)/scripts/ci/f13_guarded_correction_test.py"
	$(BASH) "$(ROOT)/scripts/ci/voice-db-runtime-provisioning-contract_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/apply-migrate-jobs_test.sh"

.PHONY: a4-disposable-recovery-harness-test
a4-disposable-recovery-harness-test:
	$(BASH) "$(ROOT)/scripts/ci/a4-disposable-recovery-harness_test.sh"
	python3 "$(ROOT)/scripts/dev/full_profile_restore_test.py"

.PHONY: phase0-fixture-test
phase0-fixture-test:
	python3 "$(ROOT)/scripts/ci/phase0-fixture_test.py"
	python3 "$(ROOT)/scripts/ci/bot-membership-source_test.py"

.PHONY: staging-observability-test
staging-observability-test:
	$(BASH) "$(ROOT)/scripts/staging/apply-observability_test.sh"
	$(BASH) "$(ROOT)/scripts/staging/lib/kubectl-secret_test.sh"

generate-staging-services:
	$(BASH) "$(ROOT)/scripts/ci/generate-staging-go-services.sh"

# Same as build-all plus protobuf compatibility vs master (fails if master ref missing)
build-all-breaking: build-all buf-breaking-ci
