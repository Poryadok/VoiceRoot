import 'package:flutter/material.dart';

import '../../theme/voice_colors.dart';
import '../../theme/voice_metrics.dart';

/// Non-blocking success toast for the v3 "Overlay / Report / Success" frame.
///
/// Reference: `docs/design/screen-controls.md` §52 and the
/// `sv3-report-success` target in `tmp/penpot-v3-html-gallery/fragments/
/// standalone-space-bots-report.html`.
///
/// Rendered as the `content` of a floating [SnackBar] with `elevation: 0`
/// (see `report_sheet.dart`). The toast owns its own surface, 1 px border,
/// soft shadow and dismiss control so that no Material elevation artefact
/// (the 6 px black band) is produced.
class VoiceSuccessToast extends StatelessWidget {
  const VoiceSuccessToast({
    super.key,
    required this.title,
    required this.message,
    required this.onDismiss,
  });

  static const Key markKey = Key('report_success_mark');
  static const Key titleKey = Key('report_success_title');
  static const Key messageKey = Key('report_success_message');
  static const Key dismissKey = Key('report_success_dismiss');

  final String title;
  final String message;
  final VoidCallback onDismiss;

  @override
  Widget build(BuildContext context) {
    final voice = VoiceColors.of(context);
    final metrics = context.voiceMetrics;
    final textTheme = Theme.of(context).textTheme;
    final isDesktop = MediaQuery.sizeOf(context).width >= 600;

    final horizontalPadding = isDesktop ? 14.0 : 16.0;
    final verticalPadding = isDesktop ? 14.0 : 16.0;
    final gap = isDesktop ? 10.0 : 12.0;
    final radius = metrics.corner('lg', fallback: 8);

    return Semantics(
      container: true,
      liveRegion: true,
      label: title,
      child: Container(
        width: isDesktop ? 340 : null,
        padding: EdgeInsets.symmetric(
          horizontal: horizontalPadding,
          vertical: verticalPadding,
        ),
        decoration: BoxDecoration(
          color: voice.surface,
          border: Border.all(color: voice.borderDefault, width: 1),
          borderRadius: BorderRadius.circular(radius),
          boxShadow: const [
            BoxShadow(
              color: Color(0x29000000), // rgba(0,0,0,.16)
              offset: Offset(0, 12),
              blurRadius: 36,
            ),
          ],
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.center,
          children: [
            SizedBox(
              width: 40,
              height: 40,
              child: ExcludeSemantics(
                child: Container(
                  key: markKey,
                  width: 40,
                  height: 40,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: voice.success.withValues(alpha: 0.12),
                    shape: BoxShape.circle,
                    border: Border.all(color: voice.success, width: 1),
                  ),
                  child: Icon(
                    Icons.check,
                    size: 20,
                    color: voice.success,
                  ),
                ),
              ),
            ),
            SizedBox(width: gap),
            Expanded(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    key: titleKey,
                    title,
                    style: textTheme.titleSmall?.copyWith(
                      color: voice.textPrimary,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  Text(
                    key: messageKey,
                    message,
                    style: textTheme.bodyMedium?.copyWith(
                      color: voice.textSecondary,
                    ),
                  ),
                ],
              ),
            ),
            SizedBox(
              width: 36,
              child: IconButton(
                key: dismissKey,
                tooltip: MaterialLocalizations.of(context).closeButtonTooltip,
                onPressed: onDismiss,
                icon: Icon(Icons.close, color: voice.textSecondary),
                visualDensity: VisualDensity.compact,
              ),
            ),
          ],
        ),
      ),
    );
  }
}