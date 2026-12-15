import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../backend/user_privacy_client.dart';
import '../../l10n/app_localizations.dart';
import '../../state/auth_providers.dart';
import '../../state/trust_providers.dart';
import '../../theme/voice_colors.dart';
import '../api_error_messages.dart';
import '../core/voice_primary_button.dart';
import '../core/voice_skeleton.dart';
import '../core/voice_state_panel.dart';
import 'privacy_audience_picker.dart';
import 'privacy_presets.dart';
import 'settings_scaffold.dart';

/// Privacy presets and per-field visibility controls.
class PrivacySettingsScreen extends ConsumerStatefulWidget {
  const PrivacySettingsScreen({super.key});

  static const Key screenKey = Key('privacy_settings_screen');
  static const Key presetKey = Key('privacy_preset');
  static const Key allowDmKey = Key('privacy_allow_dm');
  static const Key allowForwardKey = Key('privacy_allow_forward');
  static const Key showReadReceiptsKey = Key('privacy_show_read_receipts');
  static const Key saveButtonKey = Key('privacy_save');

  @override
  ConsumerState<PrivacySettingsScreen> createState() =>
      _PrivacySettingsScreenState();
}

class _PrivacySettingsScreenState extends ConsumerState<PrivacySettingsScreen> {
  VoicePrivacySettings? _settings;
  VoicePrivacySettings? _savedSettings;
  var _loading = true;
  bool _guardRegistered = false;
  Future<bool> Function()? _guard;
  var _saving = false;
  String? _error;
  int? _errorStatusCode;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final guards = SettingsDetailScope.leaveGuardsOf(context);
    if (guards == null || _guardRegistered) return;
    _guard = () => _confirmDiscard();
    guards.register(_guard!);
    _guardRegistered = true;
  }

  @override
  void dispose() {
    if (_guardRegistered && _guard != null) {
      SettingsDetailScope.leaveGuardsOf(context)?.unregister(_guard!);
    }
    super.dispose();
  }

  Future<void> _load() async {
    final auth = ref.read(authorizationHeaderProvider);
    final profileId = ref.read(authControllerProvider).activeProfileId;
    if (auth == null || profileId == null) {
      setState(() {
        _loading = false;
        _error = 'not authenticated';
      });
      return;
    }

    final result = await ref
        .read(voiceUserPrivacyClientProvider)
        .getPrivacy(authorization: auth);

    if (!mounted) return;
    switch (result) {
      case UserPrivacyApiOk(:final data):
        setState(() {
          _settings = data;
          _savedSettings = data;
          _loading = false;
          _error = null;
          _errorStatusCode = null;
        });
      case UserPrivacyApiFailure(:final message, :final statusCode):
        setState(() {
          _loading = false;
          _error = message;
          _errorStatusCode = statusCode;
        });
    }
  }

  Future<void> _save() async {
    final settings = _settings;
    final auth = ref.read(authorizationHeaderProvider);
    if (settings == null || auth == null) return;

    setState(() {
      _saving = true;
      _error = null;
      _errorStatusCode = null;
    });

    final result = await ref
        .read(voiceUserPrivacyClientProvider)
        .updatePrivacy(authorization: auth, settings: settings);

    if (!mounted) return;
    switch (result) {
      case UserPrivacyApiOk(:final data):
        setState(() {
          _settings = data;
          _savedSettings = data;
          _saving = false;
        });
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(AppLocalizations.of(context)!.privacySaved)),
        );
      case UserPrivacyApiFailure(:final message, :final statusCode):
        setState(() {
          _saving = false;
          _error = message;
          _errorStatusCode = statusCode;
        });
    }
  }

  bool _isDirty() {
    final current = _settings;
    final saved = _savedSettings;
    if (current == null || saved == null) return false;
    return !_samePrivacy(current, saved);
  }

  bool _samePrivacy(VoicePrivacySettings a, VoicePrivacySettings b) {
    return a.profileId == b.profileId &&
        a.preset == b.preset &&
        a.showOnline == b.showOnline &&
        a.showGameStatus == b.showGameStatus &&
        a.showMmRating == b.showMmRating &&
        a.showPhone == b.showPhone &&
        a.showStories == b.showStories &&
        a.allowDm == b.allowDm &&
        a.allowFriendRequests == b.allowFriendRequests &&
        a.allowGuestDm == b.allowGuestDm &&
        a.allowPhoneSearch == b.allowPhoneSearch &&
        a.allowCalls == b.allowCalls &&
        a.allowChatSpaceInvites == b.allowChatSpaceInvites &&
        a.allowFiles == b.allowFiles &&
        a.allowVoiceMessages == b.allowVoiceMessages &&
        a.allowForward == b.allowForward &&
        a.showReadReceipts == b.showReadReceipts;
  }

  Future<bool> _confirmDiscard() async {
    if (!_isDirty()) return true;
    if (!mounted) return true;
    final l10n = AppLocalizations.of(context)!;
    final result = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(l10n.settingsUnsavedChangesTitle),
        content: Text(l10n.settingsUnsavedChangesMessage),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: Text(l10n.commonCancel),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: Text(l10n.commonDiscard),
          ),
        ],
      ),
    );
    if (result == true) {
      if (_savedSettings != null) {
        setState(() => _settings = _savedSettings);
      }
      return true;
    }
    return false;
  }

  void _applyPreset(String preset) {
    final profileId = ref.read(authControllerProvider).activeProfileId;
    if (profileId == null) return;
    setState(() {
      _settings = PrivacyPresetDefaults.forPreset(preset, profileId: profileId);
    });
  }

  String _presetLabel(AppLocalizations l10n, String preset) {
    return switch (preset) {
      'personal' => l10n.privacyPresetPersonal,
      'gaming' => l10n.privacyPresetGaming,
      'work' => l10n.privacyPresetWork,
      _ => preset,
    };
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final voice = VoiceColors.of(context);
    final settings = _settings;

    return Scaffold(
      key: PrivacySettingsScreen.screenKey,
      backgroundColor: voice.canvas,
      appBar: AppBar(
        title: Text(l10n.privacySettingsTitle),
        backgroundColor: voice.surface,
      ),
      body: SafeArea(
        child: _loading
            ? const VoiceListSkeleton(rowCount: 6)
            : settings == null
            ? VoiceStatePanel(
                title: l10n.privacyLoadError,
                message: settingsLoadErrorMessage(
                  l10n,
                  _error,
                  statusCode: _errorStatusCode,
                  fallback: l10n.privacyLoadError,
                ),
                icon: Icons.cloud_off_outlined,
                actionLabel: l10n.commonRetry,
                onAction: _load,
              )
            : SingleChildScrollView(
                padding: const EdgeInsets.all(24),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(
                      l10n.privacyPresetTitle,
                      style: TextStyle(color: voice.textSecondary),
                    ),
                    const SizedBox(height: 8),
                    SegmentedButton<String>(
                      key: PrivacySettingsScreen.presetKey,
                      segments: [
                        for (final preset in PrivacyPresetDefaults.presets)
                          ButtonSegment(
                            value: preset,
                            label: Text(_presetLabel(l10n, preset)),
                          ),
                      ],
                      selected: {settings.preset},
                      onSelectionChanged: (next) => _applyPreset(next.single),
                    ),
                    const SizedBox(height: 24),
                    _VisibilitySection(
                      l10n: l10n,
                      voice: voice,
                      settings: settings,
                      onChanged: (next) => setState(() => _settings = next),
                    ),
                    const SizedBox(height: 24),
                    _ActionsSection(
                      l10n: l10n,
                      voice: voice,
                      settings: settings,
                      onChanged: (next) => setState(() => _settings = next),
                    ),
                    SwitchListTile(
                      title: Text(l10n.privacyAllowGuestDm),
                      value: settings.allowGuestDm,
                      onChanged: (v) => setState(
                        () => _settings = settings.copyWith(allowGuestDm: v),
                      ),
                    ),
                    SwitchListTile(
                      key: PrivacySettingsScreen.allowForwardKey,
                      title: Text(l10n.privacyAllowForward),
                      value: settings.allowForward,
                      onChanged: (v) => setState(
                        () => _settings = settings.copyWith(allowForward: v),
                      ),
                    ),
                    SwitchListTile(
                      key: PrivacySettingsScreen.showReadReceiptsKey,
                      title: Text(l10n.privacyShowReadReceipts),
                      value: settings.showReadReceipts,
                      onChanged: (v) => setState(
                        () =>
                            _settings = settings.copyWith(showReadReceipts: v),
                      ),
                    ),
                    if (_error != null) ...[
                      const SizedBox(height: 12),
                      Text(
                        commonActionErrorMessage(
                          l10n,
                          statusCode: _errorStatusCode,
                        ),
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.error,
                        ),
                      ),
                    ],
                    const SizedBox(height: 24),
                    VoicePrimaryButton(
                      key: PrivacySettingsScreen.saveButtonKey,
                      onPressed: _saving ? null : _save,
                      isLoading: _saving,
                      child: Text(l10n.commonSave),
                    ),
                  ],
                ),
              ),
      ),
    );
  }
}

class _VisibilitySection extends StatelessWidget {
  const _VisibilitySection({
    required this.l10n,
    required this.voice,
    required this.settings,
    required this.onChanged,
  });

  final AppLocalizations l10n;
  final VoiceColors voice;
  final VoicePrivacySettings settings;
  final ValueChanged<VoicePrivacySettings> onChanged;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          l10n.privacyVisibilityTitle,
          style: TextStyle(color: voice.textSecondary),
        ),
        const SizedBox(height: 12),
        PrivacyAudiencePicker(
          label: l10n.privacyShowOnline,
          value: settings.showOnline,
          onChanged: (v) => onChanged(settings.copyWith(showOnline: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyShowGameStatus,
          value: settings.showGameStatus,
          showIncludeGuests: true,
          onChanged: (v) => onChanged(settings.copyWith(showGameStatus: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyShowMmRating,
          value: settings.showMmRating,
          showIncludeGuests: true,
          onChanged: (v) => onChanged(settings.copyWith(showMmRating: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyShowPhone,
          value: settings.showPhone,
          onChanged: (v) => onChanged(settings.copyWith(showPhone: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyShowStories,
          value: settings.showStories,
          showIncludeGuests: true,
          onChanged: (v) => onChanged(settings.copyWith(showStories: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyAllowFriendRequests,
          value: settings.allowFriendRequests,
          onChanged: (v) =>
              onChanged(settings.copyWith(allowFriendRequests: v)),
        ),
      ],
    );
  }
}

class _ActionsSection extends StatelessWidget {
  const _ActionsSection({
    required this.l10n,
    required this.voice,
    required this.settings,
    required this.onChanged,
  });

  final AppLocalizations l10n;
  final VoiceColors voice;
  final VoicePrivacySettings settings;
  final ValueChanged<VoicePrivacySettings> onChanged;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Text(
          l10n.privacyActionsTitle,
          style: TextStyle(color: voice.textSecondary),
        ),
        const SizedBox(height: 12),
        PrivacyAudiencePicker(
          key: PrivacySettingsScreen.allowDmKey,
          label: l10n.privacyAllowDm,
          value: settings.allowDm,
          onChanged: (v) => onChanged(settings.copyWith(allowDm: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyAllowPhoneSearch,
          value: settings.allowPhoneSearch,
          onChanged: (v) => onChanged(settings.copyWith(allowPhoneSearch: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyAllowCalls,
          value: settings.allowCalls,
          onChanged: (v) => onChanged(settings.copyWith(allowCalls: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyAllowChatSpaceInvites,
          value: settings.allowChatSpaceInvites,
          onChanged: (v) =>
              onChanged(settings.copyWith(allowChatSpaceInvites: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyAllowFiles,
          value: settings.allowFiles,
          onChanged: (v) => onChanged(settings.copyWith(allowFiles: v)),
        ),
        const SizedBox(height: 16),
        PrivacyAudiencePicker(
          label: l10n.privacyAllowVoiceMessages,
          value: settings.allowVoiceMessages,
          onChanged: (v) => onChanged(settings.copyWith(allowVoiceMessages: v)),
        ),
      ],
    );
  }
}
