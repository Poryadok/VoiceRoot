import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:voice_frontend/backend/auth_session_storage.dart';
import 'package:voice_frontend/backend/gateway_config.dart';
import 'package:voice_frontend/l10n/app_localizations.dart';
import 'package:voice_frontend/state/auth_providers.dart';
import 'package:voice_frontend/state/gateway_providers.dart';
import 'package:voice_frontend/theme/voice_theme.dart';
import 'package:voice_frontend/theme/voice_token_catalog.dart';
import 'package:voice_frontend/ui/settings/sticker_settings_screen.dart';

import 'support/auth_test_overrides.dart';
import 'support/voice_test_theme.dart';

const _packs =
    '{"packs":[{"id":"system","title":"Voice Basics","is_system":true,"sticker_count":24},{"id":"own","title":"Aurora Cats","creator_profile_id":"prof-test","sticker_count":18},{"id":"other","title":"Shared","creator_profile_id":"another","sticker_count":2}]}';

void main() {
  testWidgets(
    'embedded destination keeps one header and scroll body without a nested scaffold',
    (tester) async {
      await _pump(
        tester,
        MockClient((_) async => http.Response(_packs, 200)),
        embedded: true,
      );
      final screen = find.byKey(const Key('sticker_settings_screen'));
      expect(
        find.descendant(of: screen, matching: find.byType(Scaffold)),
        findsNothing,
      );
      expect(find.text('Stickers'), findsOneWidget);
      expect(find.text('Voice Basics'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'logout hides an open removal confirmation and prevents an old identity write',
    (tester) async {
      var deletes = 0;
      final container = await _pump(
        tester,
        MockClient((request) async {
          if (request.method == 'DELETE') deletes++;
          return http.Response(_packs, 200);
        }),
      );
      await tester.tap(find.byKey(const Key('sticker_remove_own')));
      await tester.pumpAndSettle();
      await container
          .read(authControllerProvider.notifier)
          .logoutIfCurrent(
            container.read(authControllerProvider).session!,
            serverAlreadyRevoked: true,
          );
      await tester.pumpAndSettle();
      expect(find.textContaining('Aurora Cats'), findsNothing);
      expect(
        tester
            .widget<TextButton>(find.byKey(const Key('sticker_confirm_remove')))
            .onPressed,
        isNull,
      );
      expect(deletes, 0);
    },
  );

  testWidgets(
    'preview uses authorized File URL and recovers failed bytes without sending a message',
    (tester) async {
      final requests = <http.Request>[];
      var urls = 0;
      await _pump(
        tester,
        MockClient((request) async {
          requests.add(request);
          if (request.url.path == '/api/v1/sticker-packs') {
            return http.Response(
              '{"packs":[{"id":"system","title":"Voice Basics","is_system":true,"stickers":[{"id":"sticker","file_id":"asset","emoji":"cat","width":512,"height":512}]}]}',
              200,
            );
          }
          if (request.url.path == '/api/v1/files/asset/url') {
            expect(request.headers['authorization'], 'Bearer test-access');
            urls++;
            return http.Response(
              urls == 1
                  ? '{}'
                  : '{"presigned_get_url":"https://cdn.test/sticker.webp"}',
              urls == 1 ? 503 : 200,
            );
          }
          expect(request.headers['authorization'], isNull);
          return http.Response.bytes(
            base64Decode(
              'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=',
            ),
            200,
          );
        }),
      );
      await tester.tap(find.byKey(const Key('sticker_open_system')));
      await tester.pumpAndSettle();
      final retry = tester.widget<IconButton>(
        find.byWidgetPredicate(
          (widget) => widget is IconButton && widget.tooltip == 'Retry',
        ),
      );
      await tester.runAsync(() async {
        // Start bounded streamed I/O outside WidgetTester's gesture fake zone.
        retry.onPressed!();
        await Future<void>.delayed(const Duration(milliseconds: 100));
      });
      expect(requests.map((r) => r.url.path).toList(), [
        '/api/v1/sticker-packs',
        '/api/v1/files/asset/url',
        '/api/v1/files/asset/url',
        '/sticker.webp',
      ]);
      // Subscribe FutureBuilder to the real-zone download future, then let its
      // completion callback return to the widget binding before settling.
      await tester.pump();
      await tester.runAsync(() => Future<void>.delayed(Duration.zero));
      await tester.pumpAndSettle();
      expect(urls, 2);
      expect(find.byType(Image), findsOneWidget);
      expect(find.byTooltip('Retry'), findsNothing);
      expect(requests.every((r) => r.method == 'GET'), isTrue);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'system and foreign packs cannot be removed; own removal confirms and persists',
    (tester) async {
      final requests = <http.Request>[];
      await _pump(
        tester,
        MockClient((request) async {
          requests.add(request);
          return http.Response(
            request.method == 'DELETE' ? '' : _packs,
            request.method == 'DELETE' ? 204 : 200,
          );
        }),
      );
      expect(find.byKey(const Key('sticker_remove_system')), findsNothing);
      expect(find.byKey(const Key('sticker_remove_other')), findsNothing);
      await tester.tap(find.byKey(const Key('sticker_remove_own')));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Cancel'));
      await tester.pumpAndSettle();
      expect(requests.where((r) => r.method == 'DELETE'), isEmpty);
      await tester.tap(find.byKey(const Key('sticker_remove_own')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('sticker_confirm_remove')));
      await tester.pumpAndSettle();
      expect(requests.last.method, 'DELETE');
      expect(requests.last.url.path, '/api/v1/sticker-packs/own');
      expect(find.text('Aurora Cats'), findsNothing);
      expect(find.text('Voice Basics'), findsOneWidget);
    },
  );

  testWidgets('load and remove failures retain data and allow retry', (
    tester,
  ) async {
    var loads = 0;
    var deletes = 0;
    await _pump(
      tester,
      MockClient((request) async {
        if (request.method == 'DELETE') {
          deletes++;
          return http.Response('', deletes == 1 ? 503 : 204);
        }
        loads++;
        return http.Response(
          loads == 1 ? '{}' : _packs,
          loads == 1 ? 503 : 200,
        );
      }),
    );
    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();
    for (var i = 0; i < 2; i++) {
      await tester.tap(find.byKey(const Key('sticker_remove_own')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('sticker_confirm_remove')));
      await tester.pumpAndSettle();
      expect(find.text('Aurora Cats'), i == 0 ? findsOneWidget : findsNothing);
    }
    expect(loads, 2);
    expect(deletes, 2);
  });

  testWidgets('logout discards delayed packs from the old identity', (
    tester,
  ) async {
    final response = Completer<http.Response>();
    final container = await _pump(
      tester,
      MockClient((_) => response.future),
      settle: false,
    );
    await container
        .read(authControllerProvider.notifier)
        .logoutIfCurrent(
          container.read(authControllerProvider).session!,
          serverAlreadyRevoked: true,
        );
    response.complete(http.Response(_packs, 200));
    await tester.pumpAndSettle();
    expect(find.text('Aurora Cats'), findsNothing);
    expect(find.text('Sign in to view these settings'), findsOneWidget);
  });

  for (final size in [const Size(1280, 800), const Size(390, 844)]) {
    testWidgets('layout, upload constraints and pack preview at $size', (
      tester,
    ) async {
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      await _pump(tester, MockClient((_) async => http.Response(_packs, 200)));
      await _capture(
        tester,
        'stickers-${size.width.toInt()}x${size.height.toInt()}',
      );
      expect(find.textContaining('512×512'), findsOneWidget);
      await tester.tap(find.byKey(const Key('sticker_upload')));
      await tester.pumpAndSettle();
      expect(
        find.textContaining('Pack uploads are currently unavailable.'),
        findsOneWidget,
      );
      await tester.tap(find.text('Close'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('sticker_open_system')));
      await tester.pumpAndSettle();
      expect(find.text('No sticker packs found'), findsOneWidget);
      await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      await tester.pumpAndSettle();
      expect(find.text('No sticker packs found'), findsNothing);
      expect(tester.takeException(), isNull);
    });
  }
}

Future<ProviderContainer> _pump(
  WidgetTester tester,
  http.Client client, {
  bool settle = true,
  bool embedded = false,
}) async {
  ThemeData theme = voiceTestTheme();
  if (Platform.environment['STICKER_CAPTURE_DIR'] != null) {
    theme = (await tester.runAsync(() async {
      await (FontLoader(VoiceTheme.fontFamily)
            ..addFont(rootBundle.load('assets/fonts/NotoSans-Regular.ttf'))
            ..addFont(rootBundle.load('assets/fonts/NotoSans-Medium.ttf'))
            ..addFont(rootBundle.load('assets/fonts/NotoSans-SemiBold.ttf'))
            ..addFont(rootBundle.load('assets/fonts/NotoSans-Bold.ttf')))
          .load();
      final root = Platform.environment['FLUTTER_ROOT']!;
      final bytes = await File(
        '$root/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
      ).readAsBytes();
      await (FontLoader(
        'MaterialIcons',
      )..addFont(Future.value(ByteData.sublistView(bytes)))).load();
      final catalog = await VoiceTokenCatalog.load();
      return VoiceTheme.build(
        catalog: catalog,
        mode: VoiceThemeMode.light,
        profileAccent: catalog.profileAccentAt(0),
      );
    }))!;
  }
  final container = ProviderContainer(
    overrides: [
      authSessionStorageProvider.overrideWithValue(
        InMemoryAuthSessionStorage(),
      ),
      authControllerProvider.overrideWith(authenticatedAuthController),
      gatewayConfigProvider.overrideWithValue(
        const GatewayConfig(baseUrl: 'http://api.test'),
      ),
      httpClientProvider.overrideWithValue(client),
    ],
  );
  addTearDown(container.dispose);
  await container
      .read(authSessionStorageProvider)
      .write(container.read(authControllerProvider).session!);
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: RepaintBoundary(
        key: const Key('sticker_capture'),
        child: MaterialApp(
          debugShowCheckedModeBanner: false,
          theme: theme,
          locale: const Locale('en'),
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          home: embedded
              ? const Scaffold(body: StickerSettingsScreen(embedded: true))
              : const StickerSettingsScreen(),
        ),
      ),
    ),
  );
  if (settle) await tester.pumpAndSettle();
  return container;
}

Future<void> _capture(WidgetTester tester, String name) async {
  final directory = Platform.environment['STICKER_CAPTURE_DIR'];
  if (directory == null) return;
  final boundary = tester.renderObject<RenderRepaintBoundary>(
    find.byKey(const Key('sticker_capture')),
  );
  await tester.runAsync(() async {
    final image = await boundary.toImage(pixelRatio: 1);
    final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
    await File(
      '$directory/$name.png',
    ).writeAsBytes(bytes!.buffer.asUint8List());
    image.dispose();
  });
}
