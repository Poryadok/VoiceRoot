import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:voice_frontend/backend/auth_session_storage.dart';
import 'package:voice_frontend/backend/gateway_config.dart';
import 'package:voice_frontend/l10n/app_localizations.dart';
import 'package:voice_frontend/state/auth_providers.dart';
import 'package:voice_frontend/state/gateway_providers.dart';
import 'package:voice_frontend/ui/auth/register_screen.dart';

void main() {
  testWidgets('register screen renders field set', (tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          authSessionStorageProvider.overrideWithValue(
            InMemoryAuthSessionStorage(),
          ),
          gatewayConfigProvider.overrideWithValue(
            const GatewayConfig(baseUrl: 'http://api.test'),
          ),
        ],
        child: MaterialApp(
          locale: const Locale('en'),
          localizationsDelegates: AppLocalizations.localizationsDelegates,
          supportedLocales: AppLocalizations.supportedLocales,
          home: const RegisterScreen(),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byKey(RegisterScreen.displayNameFieldKey), findsOneWidget);
    expect(find.byKey(RegisterScreen.tagFieldKey), findsOneWidget);
    expect(find.byKey(RegisterScreen.emailFieldKey), findsOneWidget);
    expect(find.byKey(RegisterScreen.passwordFieldKey), findsOneWidget);
    expect(find.byKey(RegisterScreen.confirmPasswordFieldKey), findsOneWidget);
    expect(find.byKey(RegisterScreen.submitButtonKey), findsOneWidget);
  });
}
