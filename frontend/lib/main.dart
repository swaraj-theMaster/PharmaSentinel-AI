import 'package:firebase_core/firebase_core.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'app/app.dart';
import 'core/app_config.dart';
import 'core/failures.dart';
import 'models/models.dart';
import 'repositories/api_supply_repository.dart';
import 'repositories/firebase_auth_repository.dart';
import 'repositories/providers.dart';

/// PharmaSentinel AI.
///
/// * `flutter run -d chrome` → Mock mode (Stage 1/2 offline prototype).
/// * `flutter run -d chrome --dart-define=APP_MODE=api` → Emulator/API mode
///   (Firebase Auth + Firestore emulators via the local FastAPI backend).
///   scripts/start-frontend.ps1 does this for you. See README.md.
Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final config = AppConfig.fromEnvironment();
  AppUser? restored;
  String? startupProblem;
  final overrides = [appConfigProvider.overrideWithValue(config)];
  if (config.isApi) {
    try {
      if (config.isCloud) {
        final problems = config.configProblems;
        if (problems.isNotEmpty) {
          throw AppFailure(
            'config_error',
            'This build is not configured correctly: ${problems.join(' ')} '
                'It will not fall back to local or demo settings.',
          );
        }
        await Firebase.initializeApp(options: config.firebaseOptions);
      }
      final auth = FirebaseAuthRepository(config);
      overrides.add(firebaseAuthProvider.overrideWithValue(auth));
      await ApiSupplyRepository(auth.api).systemStatus(); // server clock
      restored = await auth.restoreSession(); // survives a page reload
    } on AppFailure catch (e) {
      startupProblem = e.message;
    } catch (e) {
      startupProblem = config.isCloud
          ? 'The PharmaSentinel server is not reachable right now. It may be '
                'offline for maintenance – please try again later.'
          : 'Could not contact the local services ($e).';
    }
  }
  runApp(
    ProviderScope(
      overrides: [
        ...overrides,
        initialUserProvider.overrideWithValue(restored),
        startupProblemProvider.overrideWithValue(startupProblem),
      ],
      child: const PharmaSentinelApp(),
    ),
  );
}
