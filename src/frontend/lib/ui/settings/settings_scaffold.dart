import 'package:flutter/material.dart';

import '../../l10n/app_localizations.dart';
import '../../theme/voice_colors.dart';
import '../../theme/voice_layout.dart';
import '../../theme/voice_metrics.dart';

/// Scope exposing leave-guards and embedded state to detail screens.
class SettingsDetailScope extends InheritedWidget {
  const SettingsDetailScope({
    super.key,
    required this.leaveGuards,
    required this.embedded,
    required super.child,
  });

  final SettingsLeaveGuards leaveGuards;
  final bool embedded;

  static bool isEmbedded(BuildContext context) =>
      maybeOf(context)?.embedded ?? false;

  static SettingsDetailScope? maybeOf(BuildContext context) {
    return context.dependOnInheritedWidgetOfExactType<SettingsDetailScope>();
  }

  static SettingsLeaveGuards? leaveGuardsOf(BuildContext context) =>
      maybeOf(context)?.leaveGuards;

  @override
  bool updateShouldNotify(SettingsDetailScope oldWidget) =>
      oldWidget.leaveGuards != leaveGuards || oldWidget.embedded != embedded;
}

/// Registry of async guards that must approve leaving a detail pane.
class SettingsLeaveGuards {
  final List<Future<bool> Function()> _guards = <Future<bool> Function()>[];

  void register(Future<bool> Function() guard) {
    if (!_guards.contains(guard)) _guards.add(guard);
  }

  void unregister(Future<bool> Function() guard) {
    _guards.remove(guard);
  }

  bool get isNotEmpty => _guards.isNotEmpty;

  Future<bool> canLeave() async {
    for (final guard in List<Future<bool> Function()>.from(_guards)) {
      final ok = await guard();
      if (!ok) return false;
    }
    return true;
  }
}

/// Unified 56 px detail header used by every detail pane in the shell.
class SettingsDetailBar extends StatelessWidget {
  const SettingsDetailBar({
    super.key,
    required this.title,
    this.leading,
    this.trailing,
  });

  final String title;
  final Widget? leading;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final colors = VoiceColors.of(context);
    final metrics = context.voiceMetrics;
    return Container(
      height: metrics.layoutSize('headerHeight', fallback: 56),
      padding: const EdgeInsets.symmetric(horizontal: 16),
      decoration: BoxDecoration(
        color: colors.canvas,
        border: Border(
          bottom: BorderSide(color: colors.borderDefault, width: 1),
        ),
      ),
      child: Row(
        children: [
          if (leading != null) ...[
            SizedBox(
              width: 36,
              height: 36,
              child: leading,
            ),
            const SizedBox(width: 4),
          ],
          Expanded(
            child: Text(
              title,
              style: TextStyle(
                fontSize: 16,
                height: 22 / 16,
                fontWeight: FontWeight.w600,
                color: colors.textPrimary,
              ),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ),
          ?trailing,
        ],
      ),
    );
  }
}

/// Account block: avatar + display name + @username. Badge is optional (G1).
class SettingsAccountBlock extends StatelessWidget {
  const SettingsAccountBlock({
    super.key,
    required this.profile,
    this.onRetry,
    this.isLoading = false,
    this.hasError = false,
  });

  final dynamic profile;
  final VoidCallback? onRetry;
  final bool isLoading;
  final bool hasError;

  @override
  Widget build(BuildContext context) {
    final colors = VoiceColors.of(context);
    final metrics = context.voiceMetrics;
    final avatarSize = metrics.layoutSize('avatarMd', fallback: 40);
    return Container(
      height: 80,
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        border: Border(
          bottom: BorderSide(color: colors.borderDefault, width: 1),
        ),
      ),
      child: isLoading
          ? const Center(child: LinearProgressIndicator(minHeight: 2))
          : hasError
              ? Row(
                  children: [
                    Expanded(
                      child: Text(
                        (AppLocalizations.of(context)?.backendUnavailable ?? 'backendUnavailable'),
                        style: TextStyle(color: colors.textSecondary),
                      ),
                    ),
                    if (onRetry != null)
                      IconButton(
                        onPressed: onRetry,
                        icon: const Icon(Icons.refresh, size: 20),
                        tooltip: 'Retry',
                      ),
                  ],
                )
              : (profile == null
                  ? const SizedBox.shrink()
                  : Row(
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
                    )),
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
}

/// Desktop scaffold: rail + 320 nav + detail.
class SettingsScaffold extends StatelessWidget {
  const SettingsScaffold({
    super.key,
    required this.rail,
    required this.navigation,
    required this.detail,
    this.onClose,
    required this.leaveGuards,
  });

  final Widget rail;
  final Widget navigation;
  final Widget detail;
  final VoidCallback? onClose;
  final SettingsLeaveGuards leaveGuards;

  @override
  Widget build(BuildContext context) {
    final colors = VoiceColors.of(context);
    final navWidth =
        context.voiceMetrics.layoutSize('listWidth', fallback: VoiceLayout.desktopNavigationWidth);
    return SettingsDetailScope(
      leaveGuards: leaveGuards,
      embedded: true,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          rail,
          Container(
            width: navWidth > 0 ? navWidth : VoiceLayout.desktopNavigationWidth,
            decoration: BoxDecoration(
              color: colors.surface,
              border: Border(right: BorderSide(color: colors.borderDefault)),
            ),
            child: navigation,
          ),
          Expanded(child: detail),
        ],
      ),
    );
  }
}
