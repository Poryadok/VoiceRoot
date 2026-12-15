# API Gateway

## Authenticated Space catalog

`GET /api/v1/spaces/catalog` uses the ordinary JWT/active-profile Space read
policy and calls `Space.SearchPublicSpaces`. Optional `q` lists all discoverable
cards when empty, otherwise matches name/description; `cursor` and `page_size`
map to the RPC page (default 50/max 100). Success is
`{space_list:{spaces:[{id,name,description,icon_url?,member_count,is_verified,visibility}],next_cursor?}}`
(catalog DTOv2);
protobuf zero values may be absent. Cards contain no other Space fields.
Private/deletion-frozen Spaces are omitted; pending ownership or unavailable
authority denies the whole read. Membership comes from existing `GET /api/v1/spaces`.
`visibility=public` selects the existing direct Join entrypoint;
`visibility=invite_only` selects the existing invite-link flow. Missing/unknown
visibility does not enable direct Join. This is entry-path metadata, not a
grant of admission eligibility; the server still checks every existing rule.
Admission remains owned by the existing public/invite join paths. No game or
category filter is defined. See [Space catalog](space-service.md#authenticated-space-catalog).

## Обзор

Единая точка входа для всех клиентских запросов. Маршрутизирует REST и WebSocket трафик к внутренним сервисам, применяет сквозные политики безопасности и rate limiting.

**Язык**: Go
**Фреймворк**: chi / echo (custom) или Kong

## Ответственность

- Маршрутизация HTTP/REST запросов к соответствующим сервисам; текущая Go-реализация — HTTP reverse proxy, REST → gRPC transcoding добавляется вместе с целевыми сервисами
- Проксирование WebSocket-соединений к Realtime Service
- JWT-валидация (проверка access token, извлечение claims) и чтение Redis blacklist для отозванных access token
- T056-P1 session-epoch enforcement: чтение Auth-owned Redis floor и fail-closed strict-проверка
- Rate limiting по правилам из конфигурации
- CORS, request logging, Prometheus metrics (`/metrics`)
- Версионирование API (`/api/v1/...`)
- Проверка версии клиента (endpoint `/api/v1/version`, ответ 426 при force_update; Gateway — canonical owner этой политики)
- TLS termination
- Request ID генерация и propagation (для трейсинга)

## Verified Space creator dispatch

`POST /api/v1/spaces` uses the protected Space public lifecycle client configured
by `GATEWAY_SPACE_LIFECYCLE_*`. It has no ordinary gRPC or REST fallback.
The existing protobuf request and successful HTTP200 response stay unchanged;
unknown/duplicate protobuf JSON fields are rejected before dispatch. This POST
performs one dispatch and does not retry an ambiguous result with a new token.

Creator authority requires a real Auth JWKS-validated Bearer JWT with configured
issuer and audience, blacklist and
strict session-floor checks. Static development tokens, including the static
branch of mixed authentication, cannot issue it. Account/profile IDs must be
canonical nonnil UUIDs, epoch positive, session unexpired, and the signed
`account_type` exactly `regular`; the legacy missing-type default is not proof.
The JWT projection retains the raw authenticated account type separately from
the compatibility value used by older routes.

Gateway signs `delegated_user` for audience `space`, exact full `CreateSpace`
method, complete deterministic protobuf hash, fresh transport request UUID and
JTI, verified account/profile/epoch and explicit regular type. Its lifetime is
at most 30 seconds and no longer than the authenticated session. Only this
credential and transport request ID are forwarded as authority metadata.

This producer does not activate native Space creation on its own. The receiving
Space implementation must enforce the protected method, ordinary-listener deny,
fresh Auth-owned `GetSpaceSessionEpochFloor`, replay continuity and atomic native
publication required by `SPACE-NATIVE-MEMBERSHIP-v1` / creator cases C01–C12.
Those receiver/Auth/assembled runtime proofs remain separate prerequisites.

## Qualified Story LFP consent dispatch

The additive qualified routes use ONLY the dedicated protected Story consent
client. `S` is `/api/v1/stories/{canonical_story_uuid}`:

| Method/path | Body/result |
| --- | --- |
| `POST S/lfp-consent-offer` | `{"operation_id":"stable UUID"}`; returns `{"offer":...}` |
| `GET S/lfp-consent-offer` | Current profile-scoped exact offer view |
| `POST S/lfp-consent-response` | Stable `operation_id`, exact `offer`, `response_type` = `join` or `invite`; empty HTTP204 only after durable qualified ACK |

The offer contains `protocol_version:1`, canonical `story_id`,
`story_incarnation`, `author_profile_id`, positive `offer_revision`, lowercase
64-character `criteria_sha256` and `offer_payload_sha256`, and
`offer_expires_at_unix_millis`. Response offer Story ID must equal the path.
Unknown fields, caller account/type/epoch, missing operation and malformed
selectors are rejected. Retry retains the SAME domain operation and offer;
Gateway issues a fresh exact delegated credential/request ID for each attempt.

These routes require real issuer/audience-pinned Auth JWKS, a single Bearer,
JTI blacklist and strict live Redis epoch floor. Static credentials cannot mint
this path. Exact authenticated `account_type` must be `guest` or `regular`;
compatibility regular defaults, SDK, bot/service inputs and raw identity headers
cannot supply human authority. Gateway signs the complete final typed protobuf
for audience `story`, exact full RPC/account/profile/epoch/type with a fresh JTI.

Configure all five `GATEWAY_STORY_CONSENT_GRPC_ADDR`,
`GATEWAY_STORY_CONSENT_TLS_CA_FILE`, `GATEWAY_STORY_CONSENT_TLS_SERVER_NAME`,
`GATEWAY_STORY_CONSENT_CLIENT_CERT_FILE`,
`GATEWAY_STORY_CONSENT_CLIENT_KEY_FILE`, plus existing Gateway principal keys
and `GATEWAY_SESSION_EPOCH_STRICT=true`/Redis. Partial TLS configuration fails
startup; the configured mTLS connection must become ready before serving HTTP.
No configuration leaves these qualified routes unavailable. There is no
ordinary gRPC/REST fallback. The old profile-only `lfp-response` discovery route
does not become qualified evidence.

This source wiring does not install the actual Story/MM cohort controller,
credential/DB/session factory, retention or MM acceptance composition. Those
remain prerequisites; see [Story private consent](story-service.md).

## Outbound gRPC resilience

Ordinary upstream ClientConns created by `grpcClientsFromEnv` use the shared
unary breaker contract in [MICROSERVICES](../MICROSERVICES.md#отказоустойчивость).
Each connection has independent full-method state and shared immutable
defaults; there is no enable switch or environment tuning in this slice.
OPEN/capacity admission rejects with `Unavailable` and the existing HTTP503
mapping. It never returns cached authority, empty success or fallback content.
Health Check/List bypass business state; startup/readiness semantics stay intact.

The interceptor does not replay mutations or add application retries/deadlines.
Configured grpc-go retry is disabled; transparent retries of unprocessed calls
remain possible. Dedicated protected Space lifecycle, MatchSquad member,
Matchmaking completion, Voice user and later protected transports keep their
own unchanged TLS/principal options and are outside this activation. Other Go,
Java and streaming adoption remains open; this is not all-service completion.

## Rate Limiting

Правила (из ARCHITECTURE_REQUIREMENTS.md):

| Endpoint группа       | Лимит         | Окно   |
|-----------------------|---------------|--------|
| Auth (login/register) | 5 запросов    | 15 мин |
| OTP                   | 3 запроса     | 10 мин |
| Messages (send)       | 100 сообщений | 5 сек  |
| File upload           | 10 загрузок   | 1 час  |
| Space creation        | 5 пространств | 1 день |
| Bot API               | 5000 запросов | 1 мин  |

В реализации Gateway группа **File upload** также покрывает `POST /api/v1/users/me/avatar/presigned-upload` (выдача presigned PUT для статичного аватара — [user-profile.md](../features/user-profile.md); см. ниже).

Реализация: Redis sliding window counter. Для публичных маршрутов ключ строится по IP независимо от содержимого `Authorization`; `X-Forwarded-For` учитывается только от доверенных proxy из `GATEWAY_TRUSTED_PROXY_CIDRS`. Для защищённых пользовательских маршрутов ключ строится по проверенному `user_id`. Ключ Bot применяется только на защищённых Bot-token маршрутах `/api/v1/bots/me/**`; посторонний Bot header не меняет identity защищённого пользовательского запроса.

## Маршрутизация

```
/api/v1/auth/**          → Auth Service
/api/v1/users/**         → User Service
/api/v1/friends/**       → Social Service
/api/v1/chats/**         → Chat Service
/api/v1/messages/**      → Messaging Service
/api/v1/spaces/**        → Space Service
/api/v1/roles/**         → Role Service
/api/v1/voice/**         → Voice Service
/api/v1/files/**         → File Service
/api/v1/notifications/** → Notification Service
/api/v1/search/**        → Search Service
/api/v1/matchmaking/**   → Matchmaking Service
/api/v1/moderation/**    → Moderation Service
/api/v1/subscription/**  → Subscription Service
/api/v1/bots/**          → Bot Service
/api/v1/stories/**       → Story Service
/api/v1/analytics/**     → Analytics Service (только персонал; см. раздел ниже)
/api/v1/version          → Локальный конфиг (version check)
POST /api/v1/realtime/ws-ticket → Gateway (short-lived WS ticket; JWT в заголовке)
/ws                      → Realtime Service (WebSocket upgrade; `Authorization` или `?ticket=`)
```

The caller-relative profile action check is `GET /api/v1/chats/dm-permission/{other_profile_id}` and returns only `{ "allowed": boolean }` from Chat `CanCreateDM`. Gateway preserves typed authorization/dependency errors. The route performs no chat mutation; the subsequent `POST /api/v1/chats/dm` repeats Chat authorization.

### Scheduled message REST transport

The scheduled-message lifecycle is exposed through authenticated Messaging gRPC calls. Gateway derives `x-voice-user-id` and `x-voice-profile-id` from the verified access token; request bodies and paths do not supply an acting profile or sender. Chat access is resolved by Messaging from the chat ID and authenticated profile.

| Method and route | Messaging RPC | Body/query and response |
|---|---|---|
| `POST /api/v1/messages/send` | `SendMessage` | Existing send body; optional oneof arm is a direct `scheduled_at` timestamp or `send_when_online: true`. The response is the existing union: exactly one of `message` (immediate) or `scheduled_message` (accepted schedule). |
| `GET /api/v1/messages/scheduled?chat_id=…&cursor=…&page_size=…` | `ListScheduledMessages` | `chat_id` is required by the chat-scoped RPC; cursor/page size use `CursorPageRequest`. Response fields are `scheduled_messages` and `page` (`next_cursor`, `has_more`). |
| `PATCH /api/v1/messages/scheduled/{scheduled_message_id}` | `UpdateScheduledMessage` | Optional complete `payload` and/or one direct schedule arm (`scheduled_at` or `send_when_online: true`); the path ID overrides any body ID. Response contains `scheduled_message`. |
| `DELETE /api/v1/messages/scheduled/{scheduled_message_id}` | `CancelScheduledMessage` | No body; success is `204 No Content`. |
| `POST /api/v1/messages/scheduled/{scheduled_message_id}/send-now` | `SendScheduledMessageNow` | No body; response contains the sent `message`. |

These custom routes use protobuf JSON field names and Gateway's standard gRPC error mapping (`INVALID_ARGUMENT` → 400, `NOT_FOUND` → 404, `PERMISSION_DENIED` → 403, `FAILED_PRECONDITION` → 412, `UNAVAILABLE` → 503). Owner-only pending-state rules and idempotent cancel/send-now behavior remain Messaging's authority; omitted update schedule fields retain the stored schedule.

### T14 SDK authorization routes

Gateway applies a route-specific principal policy to the Auth consumer routes.
Auth remains authoritative for authorization state, device possession, code,
redirect, PKCE, linked-credential validity, consent and profile eligibility.

| Method and route | Gateway principal | Rate limit |
|---|---|---|
| `POST /api/v1/auth/sdk/authorizations` | Verified Voice access JWT with `account_type=sdk-account` | `AuthOAuth`: 30 requests / 15 min, keyed by account |
| `GET /api/v1/auth/sdk/authorizations/{requestId}` | Verified current regular Voice access JWT | `AuthOAuth`: 30 requests / 15 min, keyed by account |
| `POST /api/v1/auth/sdk/authorizations/{requestId}/approve` | Verified current regular Voice access JWT | `AuthOAuth`: 30 requests / 15 min, keyed by account |
| `POST /api/v1/auth/sdk/authorizations/{requestId}/exchange` | No Gateway JWT; Auth validates code, exact redirect, PKCE verifier and device proof | `AuthOAuth`: 30 requests / 15 min, keyed by client IP |
| `POST /api/v1/auth/sdk/authorizations/linked-session` | Exactly one Bearer credential, forwarded for Auth linked-credential validation | `AuthOAuth`: 30 requests / 15 min, keyed by client IP |

Linked-provider Settings callback/return transport is a separate default-off
[contract](../todo/client.md#oauth-callbackresume-transport-contract-v1--target),
not an SDK authorization route. Explicit Auth REST routing is implemented for
`POST /api/v1/auth/linked-accounts/{provider}/link`,
`POST .../{provider}/results/consume`, `POST .../{provider}/attempts/{id}/cancel`
and public `GET .../{provider}/oauth-callback`. The POST routes require verified
Voice bearer context and account-keyed `AuthOAuth`; the provider callback uses
IP-keyed `AuthOAuth` without a bearer and Auth validates its stored authority.
The callback strips any supplied bearer; the POST paths accept exactly one
Bearer header and never query-only credentials. Auth remains default-off and
authoritative for state/proof/original-session binding and source finalization.

The `AuthOAuth` group is the existing Gateway OAuth limit and is applied to all
five routes by the T20 Gateway slice. SDK creation, consent view, and approval
use the verified account key. Code exchange and opaque linked-session use the
trusted-client-IP key. This is the derived T20 rate-limit decision; Auth still
validates every authorization proof and linked credential.

**WebSocket auth:** нативные клиенты — `Authorization: Bearer` на upgrade. Браузер — `POST /api/v1/realtime/ws-ticket` (JWT только в REST), затем `/ws?ticket=…` (opaque, single-use, Redis TTL ~60s). Legacy `?access_token=` на `/ws` поддерживается для совместимости; web-клиент не использует. См. [ARCHITECTURE_REQUIREMENTS.md](../ARCHITECTURE_REQUIREMENTS.md).


**[user-profile.md](../features/user-profile.md) — presigned аватар (R2, User Service, без File Service):** `POST /api/v1/users/me/avatar/presigned-upload` (JWT). Тело JSON: `content_type`, `content_length`; `profile_id` опционален (по умолчанию активный профиль из JWT → `X-Voice-Profile-Id`). Ответ — поля `upload_url`, `http_method`, `required_headers`, `expires_at`, `public_url` / `object_key` для последующего `PUT` в R2 и сохранения URL через `PATCH /api/v1/users/me` (`UpdateProfile.avatar_url`). Обход REST: тот же контракт по **gRPC** `UserService.CreateAvatarPresignedUpload` на User Service (внутренний ingress, непубличные клиенты), если edge Gateway недоступен.

**File thumbnail URL:** Gateway transcodes the
existing URL route to `FileService.GetFileURL`. `GET
/api/v1/files/{id}/url?variant=thumbnail` maps `thumbnail` to
`FILE_URL_VARIANT_THUMBNAIL`; an omitted `variant` maps to
`FILE_URL_VARIANT_UNSPECIFIED` and preserves the current download selection.
Gateway rejects every other query value locally as `InvalidArgument` / HTTP 400;
it forwards only an omitted variant or exact `thumbnail` to File. Gateway keeps
the authenticated caller and the request's `FileAccessSelector`/File ACL
contract intact; it does not make
R2 keys or direct object URLs public. The response remains the File
`presigned_get_url` and `expires_at` pair. See [file-service.md](file-service.md#thumbnail-url-variant-accepted-not-implemented).

**Phase-0 Space voice-room target routes (not implemented):** the canonical Space
room surface is owned by Voice and is listed in
[voice-service.md](voice-service.md#phase-0-space-room-media-roster-и-lifecycle-target-не-реализовано).
Gateway binds `space_id` and `voice_room_id` from the path, derives the actor only
from verified JWT, attaches its delegated-user credential, redacts it in logs, and
preserves the frozen `401/404/403/409/503` + `error_code` disclosure mapping. It
must not forward current client `space.id` assertions as authority.

**[voice-chat.md](../features/voice-chat.md) — DM-звонки через Voice Service + LiveKit:** namespace `POST/GET /api/v1/voice/**` транскодится в `VoiceService` ([voice-service.md](voice-service.md)). Клиент не отправляет WebRTC `offer/answer/ICE` в Gateway: media signaling идёт внутри LiveKit SDK; Gateway управляет только lifecycle и выдачей токена. Минимальные публичные маршруты:

| Method | Route | gRPC | Тело / параметры |
|--------|-------|------|------------------|
| `POST` | `/api/v1/voice/calls` | `StartCall` | `linked_chat`, `callee_profile_id`, `media_kind` (`audio` \| `video`) |
| `POST` | `/api/v1/voice/calls/{room_id}/accept` | `AcceptCall` | — |
| `POST` | `/api/v1/voice/calls/{room_id}/decline` | `DeclineCall` | — |
| `POST` | `/api/v1/voice/calls/{room_id}/join` | `JoinCall` | — |
| `POST` | `/api/v1/voice/calls/{room_id}/leave` | `LeaveCall` | — |
| `POST` | `/api/v1/voice/calls/{room_id}/end` | `EndCall` | — |
| `GET` | `/api/v1/voice/calls/active` | `GetActiveCall` | — |
| `GET` | `/api/v1/voice/calls/{room_id}/token` | `GetJoinToken` | — |
| `PATCH` | `/api/v1/voice/calls/{room_id}/state` | `UpdateVoiceState` | `is_muted`, `is_deafened`, `is_video_on` |
| `GET` | `/api/v1/voice/calls/{room_id}/states` | `GetVoiceStates` | — |

**Не через этот REST-префикс:** [Federation Service](federation-service.md) (S2S gRPC, отдельный ingress / mTLS). Публичные Flutter-клиенты не вызывают Analytics.

**[bots.md](../features/bots.md) — Bot API:** namespace `GET/POST/PATCH/DELETE /api/v1/bots/**` транскодится в `BotService` ([bot-service.md](bot-service.md)). Реализация: `transcode_bots.go`. Два режима auth:

- **JWT** (`Authorization: Bearer …`) — портал, клиент, install/uninstall, slash autocomplete/interactions.
- **Bot token** (`Authorization: Bot <token>`) — маршруты `…/bots/me/**` (polling, defer/complete interaction, send/edit message).

| Method | Route | gRPC | Auth | Тело / query |
|--------|-------|------|------|----------------|
| `POST` | `/api/v1/bots` | `RegisterBot` | JWT | `name`, `description`, `scopes_json` |
| `GET` | `/api/v1/bots` | `ListBots` | JWT | — |
| `GET` | `/api/v1/bots/{bot_id}` | `GetBot` | JWT | — |
| `PATCH` | `/api/v1/bots/{bot_id}` | `UpdateBot` | JWT | partial `Bot` fields |
| `DELETE` | `/api/v1/bots/{bot_id}` | `DeleteBot` | JWT | — |
| `GET` | `/api/v1/bots/slug/{slug}` | `GetBotBySlug` | JWT | публичный lookup по `slug` (deep link `voice.gg` / `voice.app`) |
| `POST` | `/api/v1/bots/{bot_id}/token/regenerate` | `RegenerateToken` | JWT | — |
| `POST` | `/api/v1/bots/{bot_id}/webhook-secret/regenerate` | `RegenerateWebhookSecret` | JWT | one-shot `webhook_secret` |
| `POST` | `/api/v1/bots/{bot_id}/manifest` | `ApplyManifest` | JWT | `manifest_yaml` |
| `POST` | `/api/v1/bots/manifest/validate` | `ValidateManifest` | JWT | `manifest_yaml` |
| `GET` | `/api/v1/bots/{bot_id}/webhook` | `GetWebhookURL` | JWT | — |
| `PATCH` | `/api/v1/bots/{bot_id}/webhook` | `SetWebhookURL` | JWT | `url` |
| `POST` | `/api/v1/bots/{bot_id}/spaces/{space_id}/install` | `InstallBotInSpace` | JWT | `allowed_chats`, `acknowledge_privileged_scopes` |
| `DELETE` | `/api/v1/bots/{bot_id}/spaces/{space_id}` | `UninstallBotFromSpace` | JWT | — |
| `GET` | `/api/v1/bots/spaces/{space_id}/installed` | `ListInstalledBots` | JWT | `InstalledBot.online` из `bot_presence` |
| `GET` | `/api/v1/bots/chats/{chat_id}` | `ListBotsInChat` | JWT | `space_id`, `chat_type` (default `CHAT_TYPE_CHANNEL`) |
| `PATCH` | `/api/v1/bots/{bot_id}/chats/{chat_id}/enabled` | `SetBotChatEnabled` | JWT | `enabled`, optional `chat`, `space_id` |
| `GET` | `/api/v1/bots/commands` | `ListSlashCommandsForChat` | JWT | `chat_id`, `chat_type`; `online` всегда в JSON (`EmitUnpopulated`) |
| `POST` | `/api/v1/bots/interactions` | `ExecuteSlashInteraction` | JWT | `chat`, `bot_id`, `command_name`, `options_json` |
| `POST` | `/api/v1/bots/autocomplete` | `AutocompleteSlashOption` | JWT | `chat`, `bot_id`, `command_name`, `option_name`, `focused_value`, `options_json` |
| `GET` | `/api/v1/bots/me/interactions/poll` | `PollEvents` (stream → JSON array) | Bot token | — |
| `POST` | `/api/v1/bots/me/interactions/defer` | `DeferResponse` | Bot token | `interaction_token` |
| `POST` | `/api/v1/bots/me/interactions/complete` | `CompleteInteraction` | Bot token | `interaction_token`, `content`, `is_ephemeral`, `deferred` |
| `POST` | `/api/v1/bots/me/messages` | `SendBotMessage` | Bot token | `chat`, `content`, optional `thread_parent_id`, `interaction_token` |
| `POST` | `/api/v1/bots/me/messages/ephemeral` | `SendEphemeral` | Bot token | `chat`, `target_profile_id`, `content` |
| `PATCH` | `/api/v1/bots/me/messages/{message_id}` | `EditBotMessage` | Bot token | `content` |
| `POST` | `/api/v1/bots/me/presence` | `TouchPresence` | Bot token | — |
| `GET` | `/api/v1/bots/me/spaces/{space_id}/members` | `ListSpaceMembersForBot` | Bot token | optional `cursor` |
| `POST` | `/api/v1/bots/me/spaces/{space_id}/roles/assign` | `AssignBotRole` | Bot token | `profile_id`, `role_id` |
| `POST` | `/api/v1/bots/me/spaces/{space_id}/roles/revoke` | `RevokeBotRole` | Bot token | `profile_id`, `role_id` |
| `POST` | `/api/v1/bots/me/chats` | `CreateBotChat` | Bot token | `space_id`, `name`, `chat_type` |
| `GET` | `/api/v1/bots/me/chats/{chat_id}/messages` | `GetChatMessagesForBot` | Bot token | `chat_type`, optional `cursor` |
| `POST` | `/api/v1/bots/me/roles` | `CreateBotRole` | Bot token | `space_id`, `name`, `permissions_mask`, `position` |
| `POST` | `/api/v1/bots/me/autocomplete/complete` | `CompleteAutocomplete` | Bot token | `request_id`, `choices` |

**Rate limits (BOT-C):** `BotRoleOps` — 100/min per bot token on `roles/assign`, `roles/revoke`, `POST /me/roles`.

**[text-chat.md](../features/text-chat.md) — Stickers and GIF (Chat catalog + provider search):** installed-pack catalog routes are transcoded to **Chat Service** ([chat-service.md](chat-service.md) § Sticker packs). The catalog uses the authenticated active profile only; it accepts no profile identifier. Provider-neutral GIF search transport is implemented with its live provider disabled; user-pack upload remains unimplemented.

| Method | Route | gRPC | Query / body |
|--------|-------|------|--------------|
| `GET` | `/api/v1/sticker-packs` | `ListInstalledStickerPacks` | — |
| `GET` | `/api/v1/sticker-packs/{pack_id}` | `GetStickerPack` | — |
| `POST` | `/api/v1/sticker-packs/{pack_id}/install` | `InstallStickerPack` | — |
| `DELETE` | `/api/v1/sticker-packs/{pack_id}` | `UninstallStickerPack` | user packs only (`is_system` → 403) |
| `POST` | `/api/v1/sticker-packs/user` | `CreateUserStickerPack` | deferred: File-ingest slice |
| `POST` | `/api/v1/sticker-packs/{pack_id}/stickers` | `AddStickersToUserPack` | deferred: File-ingest slice |
| `GET` | `/api/v1/gifs/search` | `SearchGifs` | `q`, `limit`, **`cursor`** (opaque; Chat-owned `next_cursor`) |
| `GET` | `/api/v1/gifs/trending` | `GetTrendingGifs` | optional `cursor` |
| `POST` | `/api/v1/gifs/resolve` | protected `CatalogAssetService.ResolveGifAsset` | protobuf JSON `protocol_version=1`, canonical UUID `operation_id`, `provider`, `provider_id`, `destination_chat` |

GIF metadata routes use the authenticated active profile and the standard protobuf JSON transport. Both accept `limit` (default 20, maximum 50) and opaque `cursor`; search requires nonblank `q`. Malformed, duplicate or out-of-range query parameters return 400. Responses use `Cache-Control: no-store`; any trending metadata cache belongs to Chat. Standard gRPC mapping applies: unauthenticated 401, invalid request/cursor 400, provider rate exhaustion 429, disabled/unavailable provider 503 (`error_code=unavailable`, `X-Voice-GRPC-Code: Unavailable`). No provider/key is enabled and no fake results are seeded by production startup. These routes expose search metadata only; they neither accept a remote upload URL nor authorize sending a File reference.

GIF selection requires a real issuer/audience-validated client JWT with an active
profile, explicit account type, JTI and current positive session epoch. Static
development credentials and raw identity headers cannot mint its delegated
principal. The body is strict protobuf JSON, limited to 64 KiB; unknown fields
(including actor IDs, `source_url` and client-chosen `file_id`) reject with 400.
Gateway signs a fresh transport UUID/JTI and exact whole request for Chat. The
business `operation_id` remains unchanged for safe retries/polls of that exact
selection and destination. The response contains only canonical source/File IDs,
provider tuple and File lifecycle status; pending/processing is not sendable.
Chat owns source resolution and independently verifies plaintext destination
membership. Messaging still owns final source/destination admission. All responses
use `no-store`; errors are sanitized and standard 401/400/429/503 mapping applies.

The dedicated client uses complete `GATEWAY_CHAT_CATALOG_ASSET_` settings
`GRPC_ADDR`, `TLS_CA_FILE`, `TLS_SERVER_NAME`, `CLIENT_CERT_FILE` and
`CLIENT_KEY_FILE`, with Gateway's existing principal signing issuer. Partial or
explicitly empty configuration fails readiness; a missing client returns 503.
There is no ordinary Chat or REST proxy fallback. This transport does not enable
a live provider, import executor, E2E catalog send or release capability. The
actual selected-asset → ready File → Messaging proof remains required.

Send after pick — **Messaging** `POST /api/v1/messages/...` (not File attach). File upload for pack assets — `/api/v1/files/**` with `intent=sticker`.

## Маршруты персонала (Admin API)

`/api/v1/analytics/**` — для **React Admin Panel** и внутренних операторов. После валидации JWT Gateway проверяет, что в claims есть роль персонала (набор имён и источник истины — Auth / Role; например платформенный staff и/или доступ к модераторской панели). Без этого — **403 Forbidden**. Все вызовы с чувствительными отчётами и **export** должны писаться в audit log (subject, маршрут, время) на стороне Analytics или общего аудита.

## Канонический формат клиентских API-доков

`api-gateway.md` фиксирует публичные namespace/route-группы. Табличная сводка маршрутов ↔ целевых сервисов и потоков NATS — [CONTRACT_MATRIX.md](../CONTRACT_MATRIX.md). Детальная предметная семантика описывается в документах целевых сервисов (`docs/microservices/*`).

Для каждого публичного endpoint документация должна содержать:
- HTTP method + route + auth requirement
- request/response schema (обязательные поля и типы)
- error model (status code + `error_code`)
- pagination/курсоры (где нужно)
- idempotency/повтор запроса (где нужно)

## Аутентификация

1. Клиент отправляет `Authorization: Bearer <access_token>`
2. Gateway валидирует JWT через JWKS (`GATEWAY_JWKS_URL`), issuer и audience (`GATEWAY_JWT_ISSUER`, `GATEWAY_JWT_AUDIENCE`)
3. Проверяет Redis blacklist по `jti` (`GATEWAY_JWT_BLACKLIST_PREFIX`, по умолчанию `jwt:blacklist:`)
4. В strict-режиме после успешной проверки non-empty `jti` читает Auth-owned session-epoch floor; `session_epoch` обязан быть положительным integer и быть не меньше floor
5. Извлекает claims: `sub`/`user_id`, `profile_id`, `roles`, `subscription_tier`, `jti`, `session_epoch`
6. Сохраняет проверенные claims и upstream JWT в существующем auth context при проксировании `/ws` в Realtime; отдельный downstream header для `session_epoch` этим контрактом не вводится
7. Публичные endpoints (login, register, OTP, version, health, metrics) — без JWT

### Phase-0 delegated transport

Для защищённого downstream gRPC Gateway выдаёт отдельный delegated-user bearer,
а не пересылает client JWT или `X-Voice-*` identity headers. В metadata остаются
только один `authorization: Bearer <delegated principal>` и один `x-request-id`.
Credential содержит verified account/profile, положительный `session_epoch`, exact
`aud`/full `rpc`, deterministic protobuf `request_hash`, `request_id`, `iat`,
`nbf`, `exp`, `jti`, `kid`; его TTL не более 30 s и не длиннее остатка client
session. Consumer проверяет JWKS, request binding и Auth epoch fail-closed до
handler. Общие transport, temporal и rotation правила —
[ARCHITECTURE_REQUIREMENTS.md](../ARCHITECTURE_REQUIREMENTS.md#phase-0-межсервисные-и-edge-principals-target-внедряется-по-сервисам).

### T056-P1: session epoch

Auth DB хранит `accounts.session_epoch` как durable source of truth и выдаёт его
новым access JWT положительным integer claim. В Compose после Auth migration,
startup seed и issuance preparation включён strict Gateway. Он обязан проверить
claim и Redis minimum-epoch floor: token допускается только при
`session_epoch >= floor`. После успешной JWT проверки Gateway проверяет
non-empty `jti` blacklist **до** floor. Отсутствующий/неположительный claim
даёт `invalid_token`; отсутствующий или повреждённый floor и любая ошибка/timeout
Redis дают fail-closed `auth_unavailable`; floor нельзя считать равным `1`.
Floor читается без Gateway prefix override из Auth-owned ключа
`auth:session:min_epoch:<account_id>`: положительный `int64`, без TTL, read-only
для Gateway, через общий `GATEWAY_REDIS_ADDR`/`GATEWAY_REDIS_PASSWORD`; один
запрос ограничен 2 секундами.

`GATEWAY_SESSION_EPOCH_STRICT` парсится строго: unset означает compatibility,
точные литералы `false` и `true` включают соответственно compatibility и strict;
пустая строка, whitespace, иной регистр и прочие значения — startup config error.
Strict требует `GATEWAY_REDIS_ADDR` до создания HTTP server, но не делает Redis
Ping на startup. Для JWKS validator Gateway передаёт
`WithSessionEpochRequired(strict)`: в compatibility legacy JWT без claim допустим,
но присутствующий malformed/non-positive claim всё равно invalid.

Compatibility допустим только в явно настроенном окружении вне доказанного strict
deployment; Compose strict proof не завершает rollout во всех окружениях. При обычном `/ws`, выпуске
`POST /api/v1/realtime/ws-ticket` и потреблении одноразового ticket Gateway
применяет ту же JWT → `jti` → floor проверку. Consume атомарно забирает ticket,
после чего заново валидирует сохранённый `record.UpstreamToken` и строит claims
из этой свежей проверки, а не из snapshot в ticket. Ticket уже spent при любом
последующем deny; повтор даёт `invalid_ticket`. Client `Authorization` при
ticket-upgrade не может его переопределить: upstream получает сохранённый token.
Та же проверка обязательна для обычного REST JWT. `jti` остаётся per-session
blacklist-механизмом и не заменяется epoch.

Для dev/tests допускается `GATEWAY_AUTH_MODE=static` + `GATEWAY_STATIC_TOKENS_JSON`; production должен использовать JWKS.
В JWKS-режиме `GATEWAY_REDIS_ADDR` обязателен для проверки `jti`: без него Gateway
не пропускает защищённый запрос с `jti` и отвечает `503 auth_unavailable`. Явный
`static` режим для dev/tests может работать без Redis.

## Конфигурация Gateway

BE-131 initiating transports use dedicated `GATEWAY_ROLE_AUDIT_*`,
`GATEWAY_CHAT_AUDIT_*` and `GATEWAY_BOT_ADMIN_AUDIT_*` settings. Each prefix
requires `GRPC_ADDR`, `TLS_CA_FILE`, `TLS_SERVER_NAME`, `CLIENT_CERT_FILE` and
`CLIENT_KEY_FILE` together. An explicitly empty, partial or invalid setting is
a startup error. Enabled transports require Gateway principal signing keys and
strict session epochs; startup waits for mutual-TLS readiness. The initiating
signer uses verified request-context claims with an explicit account type and
fresh exact method/body/request-ID credentials, replacing forwarded metadata.
These settings do not authorize ordinary-listener mutation fallbacks; complete
route and receiver cutover follows the exact BE-131 c8/c9 caller matrix.

| Переменная | Назначение |
|------------|------------|
| `GATEWAY_JWKS_URL` | JWKS endpoint Auth Service |
| `GATEWAY_JWT_ISSUER`, `GATEWAY_JWT_AUDIENCE` | Проверка `iss` и `aud` |
| `GATEWAY_REDIS_ADDR`, `GATEWAY_REDIS_PASSWORD` | Redis для rate limit и JWT blacklist |
| `GATEWAY_SESSION_EPOCH_STRICT` | Только точное `true` включает strict; unset/точное `false` — compatibility; прочее не даёт Gateway стартовать |
| `GATEWAY_JWT_BLACKLIST_PREFIX` | Prefix blacklist ключей; default `jwt:blacklist:` |
| `GATEWAY_PRINCIPAL_SIGNING_KEYS_DIR`, `GATEWAY_PRINCIPAL_ACTIVE_KID` | Phase-0 Gateway issuer: secret-mounted каталог с ровно двумя unencrypted PKCS#8 RSA private keys `<kid>.pem` (active + peer). `ACTIVE_KID` выбирает signing key; JWKS публикует оба sorted public keys. Неполная/некорректная конфигурация или legacy aliases `S2S_SIGNING_KEY_PEM` / `S2S_SIGNING_KID` не дают Gateway стартовать. Issuer is used by lifecycle/member routes and signs delegated-user credentials for dedicated Voice user RPCs. |
| `GATEWAY_MATCH_SQUAD_MEMBER_GRPC_ADDR` | Адрес выделенного Voice `MatchSquadMemberService` listener; маршрут не использует обычный `GATEWAY_VOICE_GRPC_ADDR`. |
| `GATEWAY_MATCH_SQUAD_MEMBER_TLS_CA_FILE`, `GATEWAY_MATCH_SQUAD_MEMBER_TLS_SERVER_NAME`, `GATEWAY_MATCH_SQUAD_MEMBER_CLIENT_CERT_FILE`, `GATEWAY_MATCH_SQUAD_MEMBER_CLIENT_KEY_FILE` | Обязательная mTLS-конфигурация выделенного Gateway → Voice member соединения. Частичная конфигурация — startup error. Настройка требует Gateway signing keys и `GATEWAY_SESSION_EPOCH_STRICT=true`; иначе startup error. |
| `GATEWAY_VOICE_USER_GRPC_ADDR`, `GATEWAY_VOICE_USER_TLS_CA_FILE`, `GATEWAY_VOICE_USER_TLS_SERVER_NAME`, `GATEWAY_VOICE_USER_CLIENT_CERT_FILE`, `GATEWAY_VOICE_USER_CLIENT_KEY_FILE` | Dedicated mTLS client для Voice Join/Leave/GetJoinToken user-principal listener. Требуется полный набор значений; отсутствующая, частичная или неисправная конфигурация делает `GetJoinToken` недоступным (503), без вызова обычного Voice client и без downgrade. DM/group/guest policy выполняется Voice по проверенному delegated principal, когда транспорт настроен. |
| `S2S_JWKS_URLS_JSON`, `S2S_JWKS_REFRESH_AFTER`, `S2S_JWKS_HARD_EXPIRY`, `S2S_UNKNOWN_KID_COOLDOWN` | **Target, not wired:** будущие Phase-0 issuer JWKS endpoints и bounded verifier cache; общий contract с downstream services. Текущий Gateway эти vars не читает, до wiring они unused. |
| `GATEWAY_TRUSTED_PROXY_CIDRS` | CIDR/IP список proxy, от которых принимается `X-Forwarded-For` |
| `GATEWAY_CORS_ALLOWED_ORIGINS` | CSV allowlist browser origins; default deny |
| `GATEWAY_REST_UPSTREAMS_JSON` / `GATEWAY_<NAMESPACE>_UPSTREAM_URL` | REST upstream routes |
| `GATEWAY_GRPC_UPSTREAMS_JSON` / `GATEWAY_<NAMESPACE>_GRPC_ADDR` | JSON-объект непустых gRPC-адресов по namespace; значение per-namespace перекрывает карту. Непустая malformed-карта, `null`, нестроковое или пустое/whitespace значение — startup error до создания HTTP listener. |
| `GATEWAY_REALTIME_UPSTREAM_URL` | `/ws` upstream Realtime Service |
| `GATEWAY_VERSION_CONFIGS_JSON`, `GATEWAY_FORCE_UPDATE_JSON` | Version policy |

### MatchSquad delegated member routes

`POST /api/v1/matchmaking/matches/{match_id}/voice/join`, `/token` и `/leave`
используют выделенный mTLS listener и `MatchSquadMemberService`. Gateway берёт
account, profile, session epoch и client expiry только из проверенных JWT claims,
строит короткоживущую delegated-user credential с точной RPC, request ID и
хэшем полного protobuf request. В upstream не пересылаются клиентский bearer и
identity headers. Join/leave сохраняют переданный operation ID; token получает
новый request ID и требует текущий `media_epoch`. Voice остаётся источником
проверки владения match/room, актуальной сессии и членства. Обычные маршруты
`/api/v1/voice/**` и обычный `VoiceService` для этого пути не используются.

### Matchmaking completion route

`POST /api/v1/matchmaking/matches/{match_id}/complete` requires the user's
verified account, profile and current session epoch from the JWT. The request
contains a stable `operationId`; Gateway binds it to the exact Matchmaking
`CompleteMatch` RPC and protobuf request before signing a short-lived delegated
principal. It sends the request over the dedicated mTLS listener, never the
ordinary Matchmaking connection, and does not forward the client bearer or
identity headers. Matchmaking authorizes the current participant and owns the
actor-scoped replay result. Replaying the same actor and operation with the same
binding returns its saved result; rebinding that actor's operation to another
request is rejected.

## Зависимости

- **Redis** — rate limiting (sliding window), чтение JWT blacklist и T056-P1 minimum-epoch floor. В strict-режиме ошибки/отсутствие floor fail-closed; зона ответственности с **Auth Service**: [ARCHITECTURE_REQUIREMENTS.md](../ARCHITECTURE_REQUIREMENTS.md) (раздел «Redis: API Gateway и Auth Service»).
- **Auth Service** — JWT public key (ротация через JWKS endpoint)
- **Version config store** — таблица `client_versions` (или эквивалентный конфиг-стор) для `/api/v1/version`

## Метрики (→ Analytics)

- `gateway_request_count` — Prometheus counter по route group, method, status code
- `gateway_request_latency_ms_sum` — суммарная latency в миллисекундах по route group, method, status code
- `gateway_ratelimit_hit` — заблокированные запросы по группе лимита
- `gateway.ws.connections` — текущие WebSocket соединения

## Масштабирование

Stateless, масштабируется горизонтально. За внешним Load Balancer (L4/L7).

## A2 Space REST contract (target)

This section freezes the next Gateway/Flutter contract. Existing route paths and
response wrappers are preserved; the complete authorization, retry, lifecycle and
audit semantics below are **target, not implemented**. New endpoints must remain
unexposed until their service contracts and negative transport tests land.
Space room **media** actions use the separate
[Voice contract](voice-service.md#phase-0-space-room-media-roster-и-lifecycle-target-не-реализовано);
room entity CRUD below still belongs to Space.

### Common wire and authorization rules

All routes below require a valid user JWT, including invite preview. Gateway
uses verified account/profile/session epoch to issue the downstream delegated
principal; raw identity headers and body actor fields confer no authority.
Space checks canonical resource ownership and the route-specific ACL before any
new mutation. Join/redeem and invite preview do not require existing membership;
completed operation replay uses the original authenticated actor and saved binding,
not a new membership/owner check. Restore uses recorded ownership while frozen.
A path ID is authoritative: a supplied matching body ID is accepted for existing
protobuf clients, but a different body ID is `400 invalid_argument`; a referenced
node/category/invite/room from another Space is never operated on.

JSON responses use protobuf `snake_case` field names, UUID strings, RFC3339 UTC
timestamps and existing response wrappers. Requests on established routes continue
to accept both protobuf `snake_case` and standard lowerCamel aliases (for example,
`max_uses` and `maxUses`); supplying both aliases for one field is
`400 invalid_argument`. Required fields are listed below; `?` means optional.
Unknown fields, invalid UUID/timestamp, duplicate query keys or invalid integer
ranges are `400 invalid_argument`. Empty optional strings are not IDs.
Responses serialize the named protobuf type using the existing Gateway rules;
`204` has no body. `Space`, `Invite`, `Category`, `VoiceRoom`, `SpaceTreeNode`,
`SpaceMembership` and `AuditLogEntry` are defined by
[Space proto](../../protos/voice/space/v1/space.proto); target additions are explicit.

Common errors use `{"error_code":"<code>","message":"<safe text>"}`: `401
unauthenticated` for absent/invalid session; `404 not_found` for missing or
undiscoverable Space/resource (including foreign-Space resource IDs); `403
permission_denied` for a discoverable action denied by policy; `409
failed_precondition` for frozen/purged Space or invalid lifecycle/member state;
`409 already_exists` for a reused operation key with different request; `429
resource_exhausted` for a rate limit; `503 unavailable` for Auth/Role/store/service
failure. Never expose gRPC internals or proof-factor distinctions. Failure before
commit changes no membership, role, tree, audit or event state. A lost response
after commit is recovered using the operation rules below.

Except join/redeem, code-holder preview, recorded-owner restore and completed
operation replay, protected reads/mutations require current membership plus the
table ACL. Owner
recognition and permission evaluation remain Role/Space contracts; an unavailable
Role does not grant access. Frozen Space is hidden to members; the owner can read
only `{space:{id,name,deletion_scheduled_at,purge_after}}` through existing
`GET /api/v1/spaces/{space_id}` and restore. For a frozen Space, non-owners receive `404 not_found`; the recorded owner
receives `409 failed_precondition` for normal operations other than the limited
read and restore. Completed replay returns only its saved outcome and never fresh
resource data; it cannot grant a new disclosure or mutation. No normal tree/invite/audit read is
allowed while frozen. Audit tombstone retention does not create public access.

### Lifecycle

`S` below is `/api/v1/spaces/{space_id}`. Each new lifecycle mutation requires a
UUID `operation_id` in JSON. `POST S/leave` remains compatible with its existing
empty-body form; clients should supply the optional idempotency header below.

| Method/path | Space RPC / ACL | JSON request | Success |
|---|---|---|---|
| `POST S/join` | `JoinSpace`; canonical visibility/entry policy, no invite-only bypass | Empty body | `200 {space_membership: SpaceMembership}` |
| `POST S/leave` | `LeaveSpace`; current member, owner must transfer first | Empty body | `204` |
| `POST S/transfer-ownership` | `TransferOwnership`; current owner, target is existing member | `{new_owner_profile_id,proof,operation_id}` | `204` |
| `DELETE S` | `DeleteSpace` target schedule; current owner | `{confirmation_name,proof,operation_id}` | `204` (scheduled, never immediate purge) |
| `POST S/restore` | `RestoreSpace` target; recorded owner before purge_after | `{operation_id}` | `200 {space: Space}` |

The transfer issue route is `POST /api/v1/auth/ownership-transfer-proof` →
Auth `IssueOwnershipTransferProof`, JWT required. Request:
`{space_id,new_owner_profile_id,operation_id,password,totp_code?,backup_code?}`;
response `200 {proof,expires_at}`. At most one second-factor field is supplied;
Auth requires it when 2FA is enabled. Auth-only storage/consume semantics are in
[auth-service.md](auth-service.md#ownership-transfer-step-up-proof-target-contract-not-implemented).
`ConsumeOwnershipTransferProof` is Space-only and has no public route.
Gateway redacts credentials and proof everywhere and never persists either.

Deletion uses a **different purpose-bound proof**, specified in
[Space lifecycle](space-service.md#a2-public-lifecycle-and-retry-contract-target).
The UI must type the exact current Space name and complete Auth factors; restore
does not require a fresh factor proof. At/after `purge_after`, restore returns
`409 failed_precondition` to the recorded owner; others receive `404 not_found`.
Concurrent restore/purge serialize so only one lifecycle transition can win.

### Invites

Management prefix is `S/invites`; lookup/redeem retain `/api/v1/invites/{code}`.
Invite code is an opaque path segment, not a UUID. No credentials/codes are logged.

| Method/path | RPC / ACL | Request | Success |
|---|---|---|---|
| `POST S/invites` | `CreateInvite`; `SPACE_MANAGE_INVITES` | `{max_uses?,expires_at?}`; max_uses integer >0, expiry in future; absence means no corresponding limit | `200 {invite: Invite}` |
| `GET S/invites` | `ListInvites`; `SPACE_MANAGE_INVITES` | No query/body | `200 {invite_list:{invites:[Invite]}}` |
| `DELETE S/invites/{invite_id}` | `RevokeInvite`; `SPACE_MANAGE_INVITES`, canonical invite belongs to S | Empty body | `204` |
| `GET /api/v1/invites/{code}` | `GetInvite`; authenticated holder of valid code, no membership prerequisite | No query/body | `200 {invite:{code,space_id,expires_at?}}` safe preview |
| `POST /api/v1/invites/{code}/join` | `JoinByInvite`; canonical entry policy and limits | Empty body | `200 {space_membership: SpaceMembership}` |

Invalid/expired/revoked/exhausted code always gives `404 not_found` without
revealing which check failed. Preview never exposes creator, usage counters,
member identities or the administrative invite ID; the safe projection replaces
current full-Invite disclosure only when the target capability is enabled.
Manage-list retains its existing unpaged wrapper, ordered `created_at DESC,id
DESC`, includes revoked/expired invites and never silently truncates. Pagination
requires a separately versioned additive contract, not an undocumented cursor.
Redeem consumes a use only after all entry requirements and approval succeed;
a current member retry does not consume another use. Pending approval returns
`409 failed_precondition` and no membership; the durable pending request is the
only permitted intermediate effect of canonical entry-policy evaluation.

### Entry policy and admission attempts (target)

`S=/api/v1/spaces/{space_id}`. These additive routes are the accepted target;
the existing empty-body join endpoints above do not accept proofs in hidden
headers or find an ambient previous submission. Account/profile and approver
identity come only from the verified principal.

| Method/path | RPC / ACL | Body | Success |
|---|---|---|---|
| `PUT S/entry-policy` | `SetEntryPolicy`; `SPACE_MANAGE_SETTINGS` | `{operation_id,expected_policy_version,policy}` complete private policy | Saved policy/version outcome; only authorized settings reads expose configured answers |
| `POST S/join-attempts` | `StartJoinAttempt`; authenticated direct applicant, public Space eligibility | `{operation_id}` | `201 {attempt_id,space_id,policy_version,expires_at,requirements,captcha_challenge_context?}` |
| `POST /api/v1/invites/{code}/join-attempts` | `StartJoinAttempt`; authenticated invite applicant, canonical invite/Space eligibility | `{operation_id}` | Same `201` safe attempt projection |
| `GET S/join-attempts/{attempt_id}` | `GetJoinAttempt`; original authenticated account **and** profile | None | `200` safe state/outcome; foreign/missing attempt is `404` |
| `POST S/join-attempts/{attempt_id}/submit` | `SubmitJoinAttempt`; original applicant | `{operation_id,answers:[{question_id,value}],captcha_token?}` | `200 {state:"admitted",space_membership}` after completed admission, or `202 {state:"pending",request_id}` after automatic AND passes and manual is required |
| `GET S/join-requests` | `ListJoinRequests`; current member + `SPACE_APPROVE_JOIN_REQUESTS` | Query `limit,cursor` | `200` pending-only page; limit default 50/max 100, opaque Space/order-bound cursor, stable `created_at,id` order |
| `GET S/join-requests/{request_id}` | `GetJoinRequest`; same review permission and membership | None | `200` authorized request detail |
| `POST S/join-requests/{request_id}/approve` | `ApproveJoinRequest`; same review permission and membership | `{operation_id}` | Durable admission outcome after final guards; no success before completion |

Request IDs and operations are UUIDs; applicant/approver selectors are not
accepted in bodies. Requirements never expose configured answers/digests.
Submitted answers are restricted to their original applicant and authorized
reviewers. Wrong answers return generic `403 permission_denied`, without a
per-question correctness oracle or side effects. Exact operation/body replay
returns the saved authorized outcome; changed payload is `409 already_exists`.
Policy revision conflict is `409 failed_precondition`. Approval is `200` only
after required Role completion; recovery in progress is `503 unavailable` with
stable operation status. Invalid invite disclosure
and pending behavior of old joins remain as specified above. Reject/cancel
endpoints and a numeric terminal-answer-retention policy are separate product
extensions. Minimal pending review has no automatic age-based expiry; the
600-second collection deadline is not a moderator deadline. Exact response
DTOs must be completed with generated contracts before exposure; no route is
implemented merely by the review permission or this table.

Policy normalization, immutable submission, collection deadline, trusted proof
binding and admission atomicity are defined in
[Space Service](space-service.md#versioned-entry-policy-target).

### Tree, category and room entities

Tree mutations require `TEXT_CHAT_CREATE_IN_SPACE`, the existing Space tree-manage
permission (including pin); read requires membership. Chat creation additionally
applies Chat's own create/limit policy. Child IDs must resolve to the path Space.

| Method/path | RPC | JSON request | Success |
|---|---|---|---|
| `GET S/tree` | `ListSpaceTree` | None | `200 {categories:[Category],nodes:[SpaceTreeNode],voice_rooms:[VoiceRoom]}` |
| `POST S/categories` | `CreateCategory` | `{name,sort_order?}` | `200 {category: Category}` |
| `POST S/voice-rooms` | `CreateVoiceRoom` | `{name}` | `200 {voice_room: VoiceRoom}` |
| `PATCH S/voice-rooms/{voice_room_id}` | `UpdateVoiceRoom` | `{name}` | `200 {voice_room: VoiceRoom}` |
| `DELETE S/voice-rooms/{voice_room_id}` | `DeleteVoiceRoom` | Empty | `204` |
| `POST S/tree/nodes` | `UpsertTreeNode` | `{node_id?,category_id?,kind,linked_chat?,voice_room_id?,sort_order?,is_system?}` | `200 {space_tree_node: SpaceTreeNode}` |
| `DELETE S/tree/nodes/{node_id}` | `RemoveTreeNode` | Empty | `204` |
| `POST S/tree/reorder` | `ReorderSpaceTree` | `{ordered_node_ids:[UUID]}` | `204` |
| `POST S/tree/nodes/{node_id}/pin` | `PinTreeNode` | Empty | `200 {space_tree_node: SpaceTreeNode}` |
| `DELETE S/tree/nodes/{node_id}/pin` | `UnpinTreeNode` | Empty | `200 {space_tree_node: SpaceTreeNode}` |
| `POST S/chats` | Chat `CreateChat`, then Space `UpsertTreeNode` | Existing `CreateChatRequest` JSON excluding actor and path-bound space_id | `200 {space_tree_node: SpaceTreeNode}` |

**Category update/delete gap:** Space `UpdateCategory` and `DeleteCategory` RPCs
exist, and their semantics are part of the target service contract, but the
current Gateway transcoder has no `PATCH` or `DELETE` handlers for
`S/categories/{category_id}`. Those HTTP routes are not implemented and are
therefore omitted from the available endpoint table. Category rename/delete
remain unsupported through the client API until Gateway routes are added.

Names are nonempty after trimming and retain service-defined limits. Sort values
are int32 >=0. Node kind is `text_chat` with `linked_chat:{id,type?}` or
`voice_room` with `voice_room_id`, never both. New public nodes cannot request
`is_system:true`; existing system nodes cannot be removed or converted. Reorder
contains each current node once without duplicates and preserves the pin-group
contract; stale/incomplete sets fail `409 failed_precondition`. Tree is an
unpaged complete snapshot in canonical category/pin/sort order. Under the target
category-delete contract, deletion moves its nodes to root without deleting
chats/rooms. Room deletion removes its
tree node and follows the Voice cleanup contract. Chat->node creation must retain
a durable operation record across both calls so retry cannot create a duplicate
Chat; a failed node link is retried/compensated before success is exposed.

### Space participant moderator mute (BE-273 accepted target; not implemented)

`POST /api/v1/spaces/{space_id}/voice-rooms/{voice_room_id}/participants/{target_profile_id}/mute`
calls protected Voice `SetVoiceRoomParticipantMute` with a Gateway-derived
delegated-user principal and canonical path IDs. Required JSON fields:
`moderator_muted` (presence-aware boolean), `operation_id` (UUID), and
`expected_moderation_version` (zero only for never-created state). Client body
actor/account/media identity is never authority. Success is a receipt with
`operation_id`, `target_profile_id`, `moderator_muted`, `self_is_muted`,
`moderation_version` and `enforcement_completed_at`; changed state leaves
`self_is_muted=true`. It does not return a grant or start the target microphone.

Use `400 invalid_argument`, `401 unauthenticated`, generic `404 not_found` for
undiscoverable/nonmember/absent resources, `403 permission_denied` for explicit
policy deny or self-target, `409 failed_precondition` for version/state/pending
conflicts, and `503 unavailable` for unknown authority/media outcome. Pre-decision
denials cause no effects; post-commit failure preserves the restriction, so the
client retries the same operation. The 24-hour ledger, version CAS, target
disclosure and confirmed-cleanup success semantics are specified by
[Voice](voice-service.md#moderator-mute-accepted-target-be-273). This target is
not an available endpoint until the coherent runtime and media proof land.

### Audit read

The audit-read implementation uses the existing delegated Gateway-to-Space
listener (`GATEWAY_SPACE_LIFECYCLE_*` / `SPACE_GATEWAY_LIFECYCLE_*` and
`SPACE_GATEWAY_PRINCIPAL_*`). It has no
ordinary-connection fallback: absent signed transport returns `503`. The query
is validated before its complete protobuf request is hashed and signed; raw
client identity headers are discarded. Space's ordinary listener rejects
`GetAuditLog`, and the protected listener rechecks current membership, exact
Role permission and frozen-Space disclosure on each page. Responses are private,
`no-store` and retain explicit empty entries/terminal cursor fields. Source
implementation is separate from exact-head integration, rollout and the pending
Flutter audit vertical; see [audit REST plan](../testing/space-audit-rest-exec-plan.md).

`GET S/audit-log` → `GetAuditLog`, membership and `SPACE_VIEW_AUDIT_LOG`.
Query: `actor_profile_id?` (UUID), `action?` (exact nonempty action string),
`from?` inclusive and `to?` exclusive (RFC3339 UTC, from < to), `page_size?`
(integer 1..100, default50), `cursor?` (opaque). Unknown action is a valid filter
with no matching rows. Success:
`200 {audit_log_list:{entries:[AuditLogEntry],next_cursor:"..."}}`;
an empty result uses `entries:[]`; the final page preserves all its returned
entries and sets only `next_cursor` to the empty string. Order is
`created_at DESC,id DESC`. `details_json` remains a redacted JSON **string**,
not a second nested wire type. Filtering never bypasses Space/actor visibility.

First page fixes an upper `(created_at,id)` snapshot ceiling. Subsequent pages use
the same filters and page size; an HMAC-signed cursor binds Space, actor/access
scope, normalized filters, ceiling, last key and expiry. Lifetime is 15 minutes
from first page; current ACL is rechecked each page. Changed filter/page size,
invalid/expired cursor is `400 invalid_argument`; access loss still denies even
with a valid cursor. No cursor creates access to a frozen/purged Space. Durable
ledger/outbox/retention semantics remain in
[space-service.md](space-service.md#phase-0-space-audit-ledger-accepted-target-runtime-not-implemented).

The proto mapping is exact: query `actor_profile_id` and `action` populate the
presence-aware optional scalar fields 3 and 4; `from` and `to` populate Timestamp
fields 5 and 6; `cursor`/`page_size` remain inside field 2 `page`. Omitted scalar
filters remain absent. A present empty scalar is invalid and is never normalized
to absence. Gateway authors no audit event; Role/Chat ingestion uses only the
protected internal contract documented by Space.

### Retry and activation

#### Ban and Unban stable intent contract

`POST /api/v1/spaces/{space_id}/bans` requires JSON
`{account_id,operation_id}` with optional `reason`, `profile_id` and matching
`space_id`. `DELETE /api/v1/spaces/{space_id}/bans/{account_id}` requires JSON
`{operation_id}`; matching body `space_id`/`account_id` are optional. Both return
`204` without a body. This Ban-specific refinement requires the caller's body
`operation_id` even though other non-lifecycle targets below permit an optional key.
It is a canonical lowercase, hyphenated, nonnil UUID, retained with the exact
request across retries/restarts; a genuinely new intent uses a new ID. Gateway
never generates a replacement intent after an ambiguous response.

An optional `Idempotency-Key` is redundant: exactly one canonical value must
equal the required body ID; header-only, empty, duplicate or mismatch is `400`.
Strict protobuf JSON accepts snake_case/lowerCamel names but rejects duplicate
aliases, unknown fields, query, empty/oversized body and invalid UUIDs. Path
Space/account IDs bind the final request; supplied body IDs must match. POST
`account_id` is required; optional `profile_id` must be a nonempty canonical UUID
when present. Optional `reason`/`profile_id` presence remains part of the binding.

The verified JWT actor supplies account/profile/session identity. Gateway signs
the final deterministic protobuf including `operation_id`, using the configured
protected Space lifecycle mTLS client, with a fresh transport request UUID and
JTI on every dispatch. These transport IDs are distinct from the stable intent.
Missing protected signer/client fails `503`; there is no ordinary-client, proxy
or automatic retry fallback. Reusing admission transport grants no moderation
permission: native Ban/Unban retain their existing MemberBan, membership, owner,
account-type and privacy checks.

The native root key is `(verified actor_profile_id,operation_id)`. Its immutable
binding includes verified actor account, RPC and the full canonical request.
Changed method/Space/account/reason/profile presence within the same actor root
is `409 already_exists`, including a changed retained expired request. Another
verified actor cannot recover/select that root; its own same UUID is a separate
key subject to current ACL. Completed exact replay returns only saved outcome,
without new effects or renewed owner/member requirements, after authenticated
binding and native catalog/permanent lifecycle-fence checks.

Malformed input is `400 invalid_argument`; immutable binding conflict is `409
already_exists`; dependency/incomplete-cohort failure is `503 unavailable`.
Active matching execution uses gRPC `FAILED_PRECONDITION` with typed
`google.rpc.ErrorInfo` domain `voice.space.moderation.v1`, reason
`INTENT_IN_PROGRESS`: only Ban/Unban map this exact combination to `409
failed_precondition`, with safe coarse text. Messages are not discriminants.
Owner Ban retains characterized generic `412 failed_precondition`; unrelated
typed details/methods keep their existing mapping. Separately owned lifecycle,
hidden-resource and permission disclosure rules remain authoritative.

For large account bans the gateway drives a bounded chunked-retirement loop.
It sets `chunked_retirement_supported` on the signed request programmatically
(clients cannot) and, while the Space reports an explicit
`operation_complete=false`, repeats the byte-identical logical request under a
fresh transport admission for each further chunk; an absent completion field
means a legacy Space finished in one shot. Chunk errors are never retried by
the gateway — a failed chunk leaves durable state and the client's next
identical request resumes it — and a Space that never completes exhausts the
64-attempt bound into `429 resource_exhausted`. The stable intent, body binding
and error mapping above are unchanged across chunks. See
[space-service.md](space-service.md#ban-and-unban-operation-identity) for the
receiver-side chunk semantics.

Completed outcome retention uses strict database wall time `< completed_at + 30
days`; equality expires. An authenticated exact matching retained expired intent
returns `412 failed_precondition`, without saved response, new effect or root
recreation. This expiry status is an explicit technical refinement. Clients never
reuse expired IDs and reconcile unknown outcomes with reads. This does not
authorize perpetual raw intent retention or guarantee reuse detection after
lawful erasure; canonical P3 erases private raw links regardless of this window.

The producer contract does not activate an unfinished native receiver or certify
replay/retention/cleanup. Caller cutover and same-SHA negative transport proof
remain required before activation; generated Dart fields alone prove no UI flow.

The implemented legacy direct/invite join transport uses the configured
`GATEWAY_SPACE_LIFECYCLE_*` mTLS client and a fresh Gateway delegated-user
credential bound to the final protobuf, method and server-generated UUID
request ID. It requires real JWT delegation validation, blacklist and strict
session-floor checks, with explicit `regular` or `guest` account type. Both
routes reject nonempty bodies and have no ordinary-client, REST proxy or
automatic retry fallback. This transport authenticates the request only;
Space-owned current eligibility, ordered AND admission, durable completion and
the assembled runtime remain separate requirements. No ambient proof is used.

Every non-lifecycle mutation above (existing or newly exposed), plus existing
join/leave, accepts optional `Idempotency-Key: <UUID>`;
new lifecycle routes use the mandatory body `operation_id`. Gateway copies the
normalized key into a target protobuf `operation_id` before signing the deterministic
request hash; it is not forwarded as an unsigned identity/operation metadata header.
If both are present
they must match. Without a key existing routes retain their characterized retry
behavior and clients must reconcile with reads before retrying creates. For new
non-lifecycle endpoints without a key, repeated PATCH applies the supplied values
under current ACL; repeated entity DELETE after the resource is absent returns
404 not_found; pinning an already pinned node or unpinning an unpinned node is a
200 no-op returning the current node, without a new audit/event effect. A missing
node still returns 404. New no-key requests never bypass current ACL or frozen
state checks. Target
Flutter always supplies a key. Space stores a durable canonical request digest
and outcome for 30 days under `(actor_profile_id,operation_id)`, binding method,
path Space and complete payload; proof uses a cryptographic digest, never plaintext.
Identical completed replay by the original verified actor returns its saved
outcome without new side effects; changed body/method/Space is `409 already_exists`.
Concurrent in-progress replay returns `409 failed_precondition` and can be retried
with the same key. Dependency failures leave resumable state, never a false success.
Clients do not reuse keys after expiry and reconcile unknown outcomes rather than
blindly reissue a destructive action. Transfer preserves its exact durable Auth
receipt contract; successful retry works after the actor ceases to be owner.

These changes require proto additions for lifecycle/proof/filter fields, signed
transport binding for the protobuf operation fields, durable store/outbox migrations,
Gateway schemas/error mapping and client contract tests. Legacy and target routes
must not form an alternative authorization bypass: enable each vertical only
after caller cutover and UI/REST/gRPC negative tests on the same SHA. This document
freezes implementation inputs; it does not make the current endpoints production ready.

### P3 lifecycle and File activation semantics

Deletion `204` is emitted only after the all-participant `FROZEN` barrier and
the database-time scheduling commit; restore `200` is emitted only after the
next-generation all-participant `LIVE` barrier. Pending/unavailable dependency
maps to `503`; malformed evidence to `400`, proof/factor/binding denial to `403`,
and conflicting immutable operation to `409`. Gateway exposes only the limited
Space lifecycle projection and never participant receipts, tombstones or proof
data.

After File activation every URL, metadata and bulk route carries a subject-bound
capability obtained by the owning service after domain authorization. Gateway
does not synthesize access from `file_id`, uploader or cached membership. A
missing selector is invalid and an ambiguous legacy selector fails closed; one
invalid or denied bulk item prevents a partial metadata response.
