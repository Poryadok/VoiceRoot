import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../l10n/app_localizations.dart';
import '../../state/auth_providers.dart';
import '../../state/social_providers.dart';
import '../../theme/voice_colors.dart';
import '../../theme/voice_layout.dart';
import '../../theme/voice_metrics.dart';
import '../a11y/voice_focus_return.dart';

import '../shell/desktop_shell_rail.dart';
import 'settings_scaffold.dart';
import 'privacy_settings_screen.dart';
import 'notification_settings_screen.dart';
import 'security_settings_screen.dart';
import 'subscription_settings_screen.dart';
import 'help_sheet.dart';
import 'appeal_sheet.dart';
import 'appearance_settings_screen.dart';
import 'accessibility_settings_screen.dart';
import 'sticker_settings_screen.dart';
import 'verification_settings_sheet.dart';

enum SettingsDestination {
  security,
  privacy,
  notifications,
  subscription,
  linkedAccounts,
  help,
  appearance,
  accessibility,
  appeal,
  stickers,
}

class SettingsSheet extends ConsumerStatefulWidget {
  const SettingsSheet({super.key, this.initialDestination});

  static const Key sheetKey = Key('settings_sheet');
  static const Key accentKey = Key('settings_accent');
  static const Key accessibilityKey = Key('settings_accessibility');

  static const Key logoutKey = Key('settings_logout');
  static const Key logoutConfirmKey = Key('settings_logout_confirm');
  static const Key logoutAcceptKey = Key('settings_logout_accept');

  final SettingsDestination? initialDestination;

  static Future<void> show(
    BuildContext context, {
    SettingsDestination? initialDestination,
  }) async {
    final focusReturn = VoiceFocusReturn.capture();
    await Navigator.of(context).push<void>(
      MaterialPageRoute<void>(
        builder: (_) => SettingsSheet(initialDestination: initialDestination),
      ),
    );
    focusReturn.restore();
  }

  @override
  ConsumerState<SettingsSheet> createState() => _SettingsSheetState();
}

class _SettingsSheetState extends ConsumerState<SettingsSheet> {
  late SettingsDestination _selected =
      widget.initialDestination ?? SettingsDestination.security;
  SettingsDestination get _initialDestination =>
      widget.initialDestination ?? SettingsDestination.security;
  final GlobalKey<NavigatorState> _detailNavigator = GlobalKey<NavigatorState>();
  final SettingsLeaveGuards _leaveGuards = SettingsLeaveGuards();
  bool _leaving = false;
  bool _logoutInFlight = false;

  Future<bool> _leaveDetail() async {
    final nav = _detailNavigator.currentState;
    if (nav != null && nav.canPop()) {
      nav.popUntil((route) => route.isFirst);
    }
    return _leaveGuards.canLeave();
  }

  Future<void> _select(SettingsDestination destination) async {
    if (_leaving) return;
    final isNarrow = VoiceLayout.isNarrow(MediaQuery.of(context).size.width);
    if (!isNarrow) {
      if (destination == _selected) return;
      final ok = await _leaveDetail();
      if (!ok || !mounted) return;
      final nav = _detailNavigator.currentState;
      if (nav != null) {
        nav.pushAndRemoveUntil(
          MaterialPageRoute<void>(builder: (_) => _detail(destination)),
          (route) => false,
        );
      }
      if (mounted) setState(() => _selected = destination);
    } else {
      await Navigator.of(context).push<void>(
        MaterialPageRoute<void>(builder: (_) => _detail(destination)),
      );
    }
  }

  Future<void> _close() async {
    if (_leaving) return;
    _leaving = true;
    try {
      final ok = await _leaveDetail();
      if (!ok || !mounted) return;
      if (Navigator.of(context).canPop()) {
        Navigator.of(context).pop();
      }
    } finally {
      _leaving = false;
    }
  }

  Future<void> _logout() async {
    if (_logoutInFlight || _leaving) return;
    _logoutInFlight = true;
    try {
      final l10n = AppLocalizations.of(context)!;
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          key: SettingsSheet.logoutConfirmKey,
          title: Text(l10n.settingsLogoutConfirmTitle),
          content: Text(l10n.settingsLogoutConfirmMessage),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(false),
              child: Text(l10n.commonCancel),
            ),
            TextButton(
              key: SettingsSheet.logoutAcceptKey,
              onPressed: () => Navigator.of(ctx).pop(true),
              child: Text(l10n.settingsLogoutConfirmAction),
            ),
          ],
        ),
      );
      if (confirmed != true || !mounted) return;
      final ok = await _leaveDetail();
      if (!ok || !mounted) return;
      await ref.read(authControllerProvider.notifier).logout();
      if (mounted && Navigator.of(context).canPop()) {
        Navigator.of(context).pop();
      }
    } finally {
      _logoutInFlight = false;
    }
  }

  Widget _detail(SettingsDestination destination) {
    switch (destination) {
      case SettingsDestination.security:
        return const SecuritySettingsScreen();
      case SettingsDestination.privacy:
        return const PrivacySettingsScreen();
      case SettingsDestination.notifications:
        return const NotificationSettingsScreen();
      case SettingsDestination.subscription:
        return const SubscriptionSettingsScreen();
      case SettingsDestination.linkedAccounts:
        return const VerificationSettingsScreen(embedded: true);
      case SettingsDestination.help:
        return Scaffold(
          body: SingleChildScrollView(child: HelpSheet()),
        );
      case SettingsDestination.appearance:
        return const AppearanceSettingsScreen(embedded: true);
      case SettingsDestination.accessibility:
        return const AccessibilitySettingsScreen(embedded: true);
      case SettingsDestination.appeal:
        return Scaffold(
          body: SingleChildScrollView(child: const AppealSheet()),
        );
      case SettingsDestination.stickers:
        return const StickerSettingsScreen(embedded: true);
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final isNarrow = VoiceLayout.isNarrow(MediaQuery.of(context).size.width);

    if (isNarrow) {
      return _MobileHub(
        selected: _selected,
        onSelect: _select,
        onLogout: _logout,
        onClose: _close,
        leaveGuards: _leaveGuards,
        title: l10n.settingsTitle,
      );
    }

    return SettingsScaffold(
      rail: DesktopShellRail(onOpenSettings: _close),
      navigation: _DesktopNavigation(
        selected: _selected,
        onSelect: _select,
        onLogout: _logout,
        leaveGuards: _leaveGuards,
      ),
      detail: Navigator(
        key: _detailNavigator,
        onGenerateRoute: (_) => MaterialPageRoute<void>(
          builder: (_) => _detail(_initialDestination),
        ),
      ),
      onClose: _close,
      leaveGuards: _leaveGuards,
    );
  }
}

class _DesktopNavigation extends ConsumerWidget {
  const _DesktopNavigation({
    required this.selected,
    required this.onSelect,
    required this.onLogout,
    required this.leaveGuards,
  });

  final SettingsDestination selected;
  final Future<void> Function(SettingsDestination) onSelect;
  final Future<void> Function() onLogout;
  final SettingsLeaveGuards leaveGuards;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final l10n = AppLocalizations.of(context)!;
    final colors = VoiceColors.of(context);
    final profileAsync = ref.watch(activeProfileProvider);
    return SettingsDetailScope(
      leaveGuards: leaveGuards,
      embedded: true,
      child: Column(
        children: [
          _accountBlock(context, ref, profileAsync, colors),
          Expanded(
            child: ListView(
              padding: const EdgeInsets.only(top: 8, bottom: 16),
              children: [
                ..._rows(context, l10n, selected, onSelect, false),
                const SizedBox(height: 7),
                _logoutRow(context, l10n, colors, onLogout),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _MobileHub extends ConsumerStatefulWidget {
  const _MobileHub({
    required this.selected,
    required this.onSelect,
    required this.onLogout,
    required this.onClose,
    required this.leaveGuards,
    required this.title,
  });

  final SettingsDestination selected;
  final Future<void> Function(SettingsDestination) onSelect;
  final Future<void> Function() onLogout;
  final VoidCallback onClose;
  final SettingsLeaveGuards leaveGuards;
  final String title;

  @override
  ConsumerState<_MobileHub> createState() => _MobileHubState();
}

class _MobileHubState extends ConsumerState<_MobileHub> {
  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context)!;
    final colors = VoiceColors.of(context);
    final profileAsync = ref.watch(activeProfileProvider);
    return PopScope(
      canPop: true,
      child: Scaffold(
        body: Column(
          children: [
            SettingsDetailBar(
              title: widget.title,
              leading: IconButton(
                key: const Key('settings_back'),
                icon: const Icon(Icons.arrow_back, size: 20),
                tooltip: MaterialLocalizations.of(context).backButtonTooltip,
                onPressed: widget.onClose,
              ),
            ),
            _accountBlock(context, ref, profileAsync, colors),
            Expanded(
              child: ListView(
                padding: const EdgeInsets.only(top: 8, bottom: 16),
                children: [
                  ..._rows(context, l10n, widget.selected, widget.onSelect, true),
                  const SizedBox(height: 7),
                  _logoutRow(context, l10n, colors, widget.onLogout),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

Widget _accountBlock(
  BuildContext context,
  WidgetRef ref,
  AsyncValue<dynamic> profileAsync,
  VoiceColors colors,
) {
  final metrics = context.voiceMetrics;
  return profileAsync.when(
    loading: () => const SizedBox(
      height: 80,
      child: Center(child: LinearProgressIndicator(minHeight: 2)),
    ),
    error: (_, _) => SizedBox(
      height: 80,
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Row(
          children: [
            Expanded(
              child: Text(
                AppLocalizations.of(context)!.backendUnavailable,
                style: TextStyle(color: colors.textSecondary),
              ),
            ),
            IconButton(
              onPressed: () => ref.invalidate(activeProfileProvider),
              icon: const Icon(Icons.refresh, size: 20),
              tooltip: AppLocalizations.of(context)!.commonRetry,
            ),
          ],
        ),
      ),
    ),
    data: (profile) {
      if (profile == null) return const SizedBox(height: 80);
      final avatarSize = metrics.layoutSize('avatarMd', fallback: 40);
      return Container(
        height: 80,
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          border: Border(bottom: BorderSide(color: colors.borderDefault)),
        ),
        child: Row(
          children: [
            CircleAvatar(
              radius: avatarSize / 2,
              backgroundColor: colors.profileAccent,
              child: Text(
                _initial(profile),
                style: TextStyle(
                  color: colors.textPrimary,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                mainAxisAlignment: MainAxisAlignment.center,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _displayName(profile),
                    style: TextStyle(
                      fontSize: 13,
                      height: 18 / 13,
                      fontWeight: FontWeight.w600,
                      color: colors.textPrimary,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  Text(
                    '@${_username(profile)}',
                    style: TextStyle(
                      fontSize: 12,
                      height: 16 / 12,
                      color: colors.textSecondary,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
          ],
        ),
      );
    },
  );
}

String _initial(dynamic p) {
  final name = _displayName(p);
  return name.isEmpty ? '?' : name[0].toUpperCase();
}

String _displayName(dynamic p) {
  try {
    final v = p.displayName;
    if (v is String && v.trim().isNotEmpty) return v;
  } catch (_) {}
  try {
    final v = p.username;
    if (v is String && v.trim().isNotEmpty) return v;
  } catch (_) {}
  return '';
}

String _username(dynamic p) {
  try {
    final v = p.username;
    if (v is String) return v;
  } catch (_) {}
  return '';
}

List<Widget> _rows(
  BuildContext context,
  AppLocalizations l10n,
  SettingsDestination selected,
  Future<void> Function(SettingsDestination) onSelect,
  bool mobile,
) {
  final items = <({Key key, String label, SettingsDestination dest})>[
    (key: const Key('settings_security'), label: l10n.securitySettingsTitle, dest: SettingsDestination.security),
    (key: const Key('settings_privacy'), label: l10n.privacySettingsTitle, dest: SettingsDestination.privacy),
    (key: const Key('settings_notifications'), label: l10n.notificationSettingsTitle, dest: SettingsDestination.notifications),
    (key: const Key('settings_subscription'), label: l10n.subscriptionSettingsTitle, dest: SettingsDestination.subscription),
    (key: const Key('settings_verification'), label: l10n.settingsNavLinkedAccounts, dest: SettingsDestination.linkedAccounts),
    (key: const Key('settings_help'), label: l10n.settingsHelp, dest: SettingsDestination.help),
    (key: const Key('settings_appearance'), label: l10n.settingsAppearance, dest: SettingsDestination.appearance),
    (key: SettingsSheet.accessibilityKey, label: l10n.settingsAccessibilityTitle, dest: SettingsDestination.accessibility),
    (key: const Key('settings_appeal'), label: l10n.appealSettingsTitle, dest: SettingsDestination.appeal),
    (key: const Key('settings_stickers'), label: l10n.settingsNavStickers, dest: SettingsDestination.stickers),
  ];

  return items.map((e) {
    final isSelected = selected == e.dest;
    return _SettingsRow(
      rowKey: e.key,
      label: e.label,
      selected: isSelected,
      showChevron: mobile,
      onTap: () => onSelect(e.dest),
    );
  }).toList();
}

class _SettingsRow extends StatelessWidget {
  const _SettingsRow({
    required this.rowKey,
    required this.label,
    required this.selected,
    required this.showChevron,
    required this.onTap,
  });

  final Key rowKey;
  final String label;
  final bool selected;
  final bool showChevron;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final colors = VoiceColors.of(context);
    return Semantics(
      selected: selected,
      button: true,
      child: InkWell(
        onTap: onTap,
        child: Container(
          key: rowKey,
          constraints: const BoxConstraints(minHeight: 64),
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
          decoration: BoxDecoration(
            border: Border(
              left: BorderSide(
                width: 3,
                color: selected ? colors.profileAccent : Colors.transparent,
              ),
            ),
          ),
          child: Row(
            children: [
              Expanded(
                child: Text(
                  label,
                  style: TextStyle(
                    fontSize: 14,
                    height: 20 / 14,
                    fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
                    color: selected ? colors.textPrimary : colors.textSecondary,
                  ),
                ),
              ),
              if (showChevron)
                Icon(Icons.chevron_right, size: 20, color: colors.textDisabled),
            ],
          ),
        ),
      ),
    );
  }
}

Widget _logoutRow(
  BuildContext context,
  AppLocalizations l10n,
  VoiceColors colors,
  Future<void> Function() onLogout,
) {
  return Semantics(
    button: true,
    child: InkWell(
      onTap: () => onLogout(),
      child: Container(
        key: SettingsSheet.logoutKey,
        constraints: const BoxConstraints(minHeight: 64),
        padding: const EdgeInsets.fromLTRB(16, 12, 16, 12),
        child: Text(
          l10n.settingsLogoutConfirmAction,
          style: TextStyle(
            fontSize: 14,
            height: 20 / 14,
            fontWeight: FontWeight.w400,
            color: colors.error,
          ),
        ),
      ),
    ),
  );
}
