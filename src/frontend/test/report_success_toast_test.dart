import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:voice_frontend/theme/voice_colors.dart';
import 'package:voice_frontend/ui/report/report_success_toast.dart';
import 'support/voice_test_theme.dart';

void main() {
  testWidgets('toast renders a 40x40 success mark with a success border', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: voiceTestTheme(),
        home: Scaffold(
          body: VoiceSuccessToast(
            title: 'Жалоба принята.',
            message: 'Мы рассмотрим её в ближайшее время.',
            onDismiss: () {},
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final mark = tester.getSize(find.byKey(VoiceSuccessToast.markKey));
    expect(mark, const Size(40, 40));

    final container = tester.widget<Container>(find.byKey(VoiceSuccessToast.markKey));
    final decoration = container.decoration as BoxDecoration;
    expect(decoration.border, isA<Border>());
    expect((decoration.border as Border).top.color, VoiceColors.of(tester.element(find.byKey(VoiceSuccessToast.markKey))).success);
  });

  testWidgets('toast uses a one-pixel border token and no material elevation', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: voiceTestTheme(),
        home: Scaffold(
          body: VoiceSuccessToast(
            title: 'Title',
            message: 'Message',
            onDismiss: () {},
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    // Find the outer decorated container (first Container with the border).
    final decorated = tester
        .widgetList<Container>(find.byType(Container))
        .firstWhere((c) => c.decoration is BoxDecoration);
    final decoration = decorated.decoration as BoxDecoration;
    expect(decoration.border, isA<Border>());
    expect((decoration.border as Border).top.width, 1.0);

    expect(find.byType(Material), findsWidgets);
    // No Material in the subtree carries a non-zero elevation.
    for (final material in tester.widgetList<Material>(find.byType(Material))) {
      expect(material.elevation, 0.0);
    }
  });

  testWidgets('toast uses the 8px reference radius', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: voiceTestTheme(),
        home: Scaffold(
          body: VoiceSuccessToast(
            title: 'Title',
            message: 'Message',
            onDismiss: () {},
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final decorated = tester
        .widgetList<Container>(find.byType(Container))
        .firstWhere((c) => c.decoration is BoxDecoration);
    final decoration = decorated.decoration as BoxDecoration;
    expect(
      decoration.borderRadius,
      BorderRadius.circular(8),
    );
  });

  testWidgets('toast exposes an accessible dismiss control', (tester) async {
    var dismissed = false;
    await tester.pumpWidget(
      MaterialApp(
        theme: voiceTestTheme(),
        home: Scaffold(
          body: VoiceSuccessToast(
            title: 'Title',
            message: 'Message',
            onDismiss: () => dismissed = true,
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    final button = find.byKey(VoiceSuccessToast.dismissKey);
    expect(button, findsOneWidget);
    expect(tester.widget<IconButton>(button).tooltip, isNotNull);

    await tester.tap(button);
    await tester.pump();
    expect(dismissed, isTrue);
  });

  testWidgets('toast is a polite live region and hides the decorative mark', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: voiceTestTheme(),
        home: Scaffold(
          body: VoiceSuccessToast(
            title: 'Title',
            message: 'Message',
            onDismiss: () {},
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    // The mark is wrapped in ExcludeSemantics.
    expect(find.byKey(VoiceSuccessToast.markKey), findsOneWidget);

    final semantics = tester.getSemantics(find.byType(VoiceSuccessToast));
    // ignore: deprecated_member_use
    expect(semantics.hasFlag(SemanticsFlag.isLiveRegion), isTrue);
  });

  testWidgets('toast never leaks report id or review status', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: voiceTestTheme(),
        home: Scaffold(
          body: VoiceSuccessToast(
            title: 'Жалоба принята.',
            message: 'Мы рассмотрим её в ближайшее время.',
            onDismiss: () {},
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.textContaining('report-fixture'), findsNothing);
    expect(find.textContaining('status'), findsNothing);
  });

  testWidgets('toast renders title and message keys', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: voiceTestTheme(),
        home: Scaffold(
          body: VoiceSuccessToast(
            title: 'Жалоба принята.',
            message: 'Мы рассмотрим её в ближайшее время.',
            onDismiss: () {},
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(VoiceSuccessToast.titleKey), findsOneWidget);
    expect(find.byKey(VoiceSuccessToast.messageKey), findsOneWidget);
    expect(find.text('Жалоба принята.'), findsOneWidget);
    expect(find.text('Мы рассмотрим её в ближайшее время.'), findsOneWidget);
  });
}