import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../backend/chats_client.dart';
import '../../backend/files_client.dart';
import '../../l10n/app_localizations.dart';
import '../../state/auth_providers.dart';
import '../../theme/voice_colors.dart';

final _stickerIdentityProvider = Provider((ref) {
  ref.watch(authControllerProvider);
  final controller = ref.read(authControllerProvider.notifier);
  return (
    controller.gatewayRequestIdentity,
    controller.sessionInstallGeneration,
  );
});

/// Installed packs are authoritative Chat data. Pack creation awaits the
/// separately specified Chat ingest contract; never upload orphan File assets.
class StickerSettingsScreen extends ConsumerStatefulWidget {
  const StickerSettingsScreen({super.key, this.embedded = false});
  final bool embedded;

  @override
  ConsumerState<StickerSettingsScreen> createState() => _StickerSettingsState();
}

class _StickerSettingsState extends ConsumerState<StickerSettingsScreen> {
  List<StickerPack> _packs = const [];
  bool _loading = true;
  bool _failed = false;
  String? _removing;
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    Future.microtask(_load);
  }

  Future<void> _load() async {
    if (!mounted) return;
    final generation = ++_generation;
    final identity = ref.read(_stickerIdentityProvider);
    final auth = ref.read(authorizationHeaderProvider);
    setState(() {
      _loading = true;
      _failed = false;
    });
    if (auth == null || identity.$1 == null) {
      setState(() {
        _loading = false;
        _packs = const [];
      });
      return;
    }
    bool current() =>
        mounted &&
        generation == _generation &&
        ref.read(_stickerIdentityProvider) == identity;
    try {
      final result = await VoiceStickerPacksClient(
        gateway: ref.read(gatewayHttpClientProvider),
      ).listInstalled(authorization: auth);
      if (!current()) return;
      setState(() {
        _loading = false;
        switch (result) {
          case ChatsApiOk<StickerPackListData>(:final data):
            _packs = data.packs;
          case ChatsApiFailure():
            _failed = true;
        }
      });
    } catch (_) {
      if (current()) {
        setState(() {
          _loading = false;
          _failed = true;
        });
      }
    }
  }

  Future<void> _remove(StickerPack pack) async {
    final profile = ref.read(authControllerProvider).activeProfileId;
    if (_removing != null ||
        pack.isSystem ||
        pack.creatorProfileId != profile) {
      return;
    }
    final identity = ref.read(_stickerIdentityProvider);
    final l10n = AppLocalizations.of(context)!;
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => Consumer(
        builder: (context, dialogRef, _) {
          final current = dialogRef.watch(_stickerIdentityProvider) == identity;
          return AlertDialog(
            title: Text(
              current
                  ? l10n.stickerSettingsRemoveTitle
                  : l10n.stickerSettingsTitle,
            ),
            content: Text(
              current
                  ? '${pack.title}\n${l10n.stickerSettingsRemoveHint}'
                  : l10n.settingsNotAuthenticated,
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: Text(l10n.commonCancel),
              ),
              TextButton(
                key: const Key('sticker_confirm_remove'),
                onPressed: current ? () => Navigator.pop(context, true) : null,
                child: Text(l10n.stickerSettingsRemove),
              ),
            ],
          );
        },
      ),
    );
    if (!mounted ||
        confirmed != true ||
        ref.read(_stickerIdentityProvider) != identity) {
      return;
    }
    final auth = ref.read(authorizationHeaderProvider);
    if (auth == null) return;
    setState(() {
      _removing = pack.id;
      _failed = false;
    });
    var success = false;
    try {
      final result = await VoiceStickerPacksClient(
        gateway: ref.read(gatewayHttpClientProvider),
      ).uninstall(authorization: auth, packId: pack.id);
      success = result is ChatsApiOk<void>;
    } catch (_) {
      /* The pack remains installed; retry uses the same API. */
    }
    if (!mounted || ref.read(_stickerIdentityProvider) != identity) return;
    setState(() {
      _removing = null;
      _failed = !success;
      if (success) {
        _packs = _packs
            .where((item) => item.id != pack.id)
            .toList(growable: false);
      }
    });
  }

  void _uploadInfo() {
    final l10n = AppLocalizations.of(context)!;
    showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(l10n.stickerSettingsUpload),
        content: Text(
          '${l10n.stickerSettingsUploadRules}\n\n${l10n.stickerSettingsUploadUnavailable}',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context),
            child: Text(l10n.stickerSettingsClose),
          ),
        ],
      ),
    );
  }

  void _preview(StickerPack pack) {
    showDialog<void>(
      context: context,
      builder: (_) => _PackPreview(pack: pack),
    );
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(_stickerIdentityProvider, (previous, next) {
      if (previous == next) return;
      _generation++;
      setState(() {
        _packs = const [];
        _removing = null;
        _failed = false;
        _loading = false;
      });
      if (next.$1 != null) unawaited(_load());
    });
    final l10n = AppLocalizations.of(context)!;
    final voice = VoiceColors.of(context);
    final profile = ref.watch(authControllerProvider).activeProfileId;
    final body = profile == null
        ? Center(child: Text(l10n.settingsNotAuthenticated))
        : LayoutBuilder(
            builder: (context, constraints) => ListView(
              padding: EdgeInsets.fromLTRB(
                constraints.maxWidth < 600 ? 16 : 20,
                16,
                constraints.maxWidth < 600 ? 16 : 20,
                28,
              ),
              children: [
                SizedBox(
                  width: double.infinity,
                  height: 40,
                  child: FilledButton.icon(
                    key: const Key('sticker_upload'),
                    onPressed: _uploadInfo,
                    icon: const Icon(Icons.upload_outlined, size: 18),
                    label: Text(l10n.stickerSettingsUpload),
                  ),
                ),
                const SizedBox(height: 18),
                Text(
                  l10n.stickerSettingsInstalled.toUpperCase(),
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: FontWeight.w600,
                    letterSpacing: .45,
                    color: voice.textSecondary,
                  ),
                ),
                const SizedBox(height: 7),
                if (_loading) const LinearProgressIndicator(),
                if (_failed)
                  Semantics(
                    liveRegion: true,
                    child: Padding(
                      padding: const EdgeInsets.symmetric(vertical: 12),
                      child: Row(
                        children: [
                          Expanded(child: Text(l10n.composerCatalogError)),
                          if (_packs.isEmpty)
                            TextButton(
                              onPressed: _load,
                              child: Text(l10n.composerCatalogRetry),
                            ),
                        ],
                      ),
                    ),
                  ),
                if (!_loading && !_failed && _packs.isEmpty)
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 24),
                    child: Text(l10n.composerStickerEmpty),
                  ),
                for (final pack in _packs)
                  Container(
                    margin: const EdgeInsets.only(bottom: 10),
                    decoration: BoxDecoration(
                      border: Border.all(color: voice.borderDefault),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Padding(
                      padding: const EdgeInsets.all(14),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              ExcludeSemantics(
                                child: Container(
                                  width: 48,
                                  height: 48,
                                  decoration: BoxDecoration(
                                    color: voice.elevated,
                                    borderRadius: BorderRadius.circular(8),
                                  ),
                                  child: const Icon(
                                    Icons.emoji_emotions_outlined,
                                  ),
                                ),
                              ),
                              const SizedBox(width: 12),
                              Expanded(
                                child: TextButton(
                                  key: Key('sticker_open_${pack.id}'),
                                  style: TextButton.styleFrom(
                                    alignment: Alignment.centerLeft,
                                    padding: EdgeInsets.zero,
                                    foregroundColor: voice.textPrimary,
                                  ),
                                  onPressed: () => _preview(pack),
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text(
                                        pack.title,
                                        style: const TextStyle(
                                          fontSize: 15,
                                          fontWeight: FontWeight.w600,
                                        ),
                                      ),
                                      Text(
                                        '${l10n.stickerSettingsCount(pack.stickerCount)}${pack.isSystem
                                            ? ' ┬╖ ${l10n.stickerSettingsSystem}'
                                            : pack.creatorProfileId == profile
                                            ? ' ┬╖ ${l10n.stickerSettingsOwn}'
                                            : ''}',
                                        style: TextStyle(
                                          fontSize: 12,
                                          color: voice.textSecondary,
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                              const SizedBox(width: 8),
                              if (!pack.isSystem &&
                                  pack.creatorProfileId == profile)
                                OutlinedButton(
                                  key: Key('sticker_remove_${pack.id}'),
                                  onPressed: _removing == null
                                      ? () => _remove(pack)
                                      : null,
                                  style: OutlinedButton.styleFrom(
                                    foregroundColor: voice.error,
                                  ),
                                  child: _removing == pack.id
                                      ? const SizedBox(
                                          width: 16,
                                          height: 16,
                                          child: CircularProgressIndicator(
                                            strokeWidth: 2,
                                          ),
                                        )
                                      : Text(l10n.stickerSettingsRemove),
                                )
                              else
                                OutlinedButton(
                                  onPressed: () => _preview(pack),
                                  child: Text(l10n.stickerSettingsOpen),
                                ),
                            ],
                          ),
                          if (pack.isSystem)
                            Padding(
                              padding: const EdgeInsets.only(top: 8),
                              child: Text(
                                l10n.stickerSettingsSystemHint,
                                style: TextStyle(
                                  fontSize: 12,
                                  color: voice.textSecondary,
                                ),
                              ),
                            ),
                        ],
                      ),
                    ),
                  ),
                Container(
                  margin: const EdgeInsets.only(top: 8),
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                      color: voice.surface,
                    border: Border.all(color: voice.borderDefault),
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Text(
                    l10n.stickerSettingsUploadRules,
                    style: TextStyle(fontSize: 12, color: voice.textSecondary),
                  ),
                ),
              ],
            ),
          );
    if (widget.embedded) {
      return ColoredBox(
        color: voice.canvas,
        child: Column(
          key: const Key('sticker_settings_screen'),
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Container(
              height: 56,
              alignment: Alignment.centerLeft,
              padding: const EdgeInsets.symmetric(horizontal: 20),
              decoration: BoxDecoration(
                border: Border(bottom: BorderSide(color: voice.borderDefault)),
              ),
              child: Semantics(
                header: true,
                child: Text(
                  l10n.stickerSettingsTitle,
                  style: const TextStyle(
                    fontSize: 17,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ),
            Expanded(child: body),
          ],
        ),
      );
    }
    return Scaffold(
      key: const Key('sticker_settings_screen'),
      backgroundColor: voice.canvas,
      appBar: AppBar(
        title: Text(l10n.stickerSettingsTitle),
        toolbarHeight: 56,
        backgroundColor: voice.canvas,
      ),
      body: body,
    );
  }
}

class _PackPreview extends ConsumerStatefulWidget {
  const _PackPreview({required this.pack});
  final StickerPack pack;
  @override
  ConsumerState<_PackPreview> createState() => _PackPreviewState();
}

class _PackPreviewState extends ConsumerState<_PackPreview> {
  late final _identity = ref.read(_stickerIdentityProvider);
  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final current = ref.watch(_stickerIdentityProvider) == _identity;
    return AlertDialog(
      title: Text(current ? widget.pack.title : l10n.stickerSettingsTitle),
      content: SizedBox(
        width: 440,
        height: 360,
        child: !current
            ? Text(l10n.settingsNotAuthenticated)
            : widget.pack.stickers.isEmpty
            ? Center(child: Text(l10n.composerStickerEmpty))
            : GridView.builder(
                gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
                  maxCrossAxisExtent: 120,
                  mainAxisSpacing: 8,
                  crossAxisSpacing: 8,
                ),
                itemCount: widget.pack.stickers.length,
                itemBuilder: (context, index) =>
                    _StickerAsset(item: widget.pack.stickers[index]),
              ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: Text(l10n.stickerSettingsClose),
        ),
      ],
    );
  }
}

class _StickerAsset extends ConsumerStatefulWidget {
  const _StickerAsset({required this.item});
  final StickerCatalogItem item;
  @override
  ConsumerState<_StickerAsset> createState() => _StickerAssetState();
}

class _StickerAssetState extends ConsumerState<_StickerAsset> {
  late Future<FilesApiResult<Uint8List>> _bytes = _fetch();
  Future<FilesApiResult<Uint8List>> _fetch() async {
    final auth = ref.read(authorizationHeaderProvider);
    if (auth == null) return const FilesApiFailure(message: 'unauthenticated');
    return VoiceFilesClient(
      gateway: ref.read(gatewayHttpClientProvider),
    ).fetchFileBytes(
      authorization: auth,
      fileId: widget.item.fileId,
      maxBytes: 512 * 1024,
    );
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    return FutureBuilder<FilesApiResult<Uint8List>>(
      future: _bytes,
      builder: (context, snapshot) {
        if (snapshot.connectionState != ConnectionState.done) {
          return const Center(child: CircularProgressIndicator());
        }
        if (snapshot.data case FilesApiOk<Uint8List>(:final data)) {
          return Image.memory(
            data,
            semanticLabel: widget.item.emoji.isEmpty
                ? l10n.stickerSettingsTitle
                : widget.item.emoji,
            errorBuilder: (_, _, _) => _retry(l10n),
          );
        }
        return _retry(l10n);
      },
    );
  }

  Widget _retry(AppLocalizations l10n) => Tooltip(
    message: l10n.stickerSettingsPreviewUnavailable,
    child: IconButton(
      onPressed: () => setState(() {
        _bytes = _fetch();
      }),
      tooltip: l10n.composerCatalogRetry,
      icon: const Icon(Icons.refresh),
    ),
  );
}
