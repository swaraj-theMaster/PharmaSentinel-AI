import 'package:firebase_core/firebase_core.dart';

/// Which data source the app uses. Chosen at start-up with
/// `--dart-define=APP_MODE=api` (see scripts/start-frontend.ps1).
///
/// * [AppMode.mock] – the Stage 1/2 offline prototype: in-memory demo data in
///   this browser tab only (reload = reset).
/// * [AppMode.api] – FastAPI backend + Firebase (either local emulators or
///   approved Cloud Firebase Spark project).
///
/// There is no automatic fallback between modes: if the API is unreachable
/// the app shows an error instead of quietly switching to mock data.
enum AppMode { mock, api }

enum AppEnv { emulator, cloud }

class AppConfig {
  const AppConfig({
    required this.mode,
    required this.apiBaseUrl,
    required this.authEmulatorHost,
    required this.projectId,
    required this.refreshInterval,
    this.env = AppEnv.emulator,
    this.firebaseApiKey = '',
    this.firebaseAppId = '',
    this.firebaseMessagingSenderId = '',
    this.firebaseAuthDomain = '',
    this.firebaseDatabaseUrl = '',
  });

  factory AppConfig.fromEnvironment() {
    const mode = String.fromEnvironment('APP_MODE', defaultValue: 'mock');
    const envRaw = String.fromEnvironment('APP_ENV', defaultValue: '');
    const api = String.fromEnvironment(
      'API_BASE_URL',
      defaultValue: 'http://127.0.0.1:8000/api/v1',
    );
    const auth = String.fromEnvironment(
      'AUTH_EMULATOR_HOST',
      defaultValue: '127.0.0.1:9099',
    );
    const project = String.fromEnvironment(
      'FIREBASE_PROJECT_ID',
      defaultValue: 'demo-pharmasentinel-ai',
    );
    const refreshSeconds = int.fromEnvironment(
      'REFRESH_SECONDS',
      defaultValue: -1,
    );
    const apiKey = String.fromEnvironment('FIREBASE_WEB_API_KEY');
    const appId = String.fromEnvironment('FIREBASE_APP_ID');
    const senderId = String.fromEnvironment('FIREBASE_MESSAGING_SENDER_ID');
    const authDomain = String.fromEnvironment('FIREBASE_AUTH_DOMAIN');
    const dbUrl = String.fromEnvironment('FIREBASE_DATABASE_URL');

    final isCloud =
        envRaw == 'cloud' || (envRaw.isEmpty && !project.startsWith('demo-'));
    final resolvedRefresh = refreshSeconds > 0
        ? refreshSeconds
        : (isCloud ? 120 : 10);

    return AppConfig(
      mode: mode == 'api' ? AppMode.api : AppMode.mock,
      env: isCloud ? AppEnv.cloud : AppEnv.emulator,
      apiBaseUrl: api,
      authEmulatorHost: auth,
      projectId: project,
      refreshInterval: Duration(seconds: resolvedRefresh),
      firebaseApiKey: apiKey,
      firebaseAppId: appId,
      firebaseMessagingSenderId: senderId,
      firebaseAuthDomain: authDomain.isNotEmpty
          ? authDomain
          : (project.isNotEmpty ? '$project.firebaseapp.com' : ''),
      firebaseDatabaseUrl: dbUrl,
    );
  }

  static const mockDefault = AppConfig(
    mode: AppMode.mock,
    env: AppEnv.emulator,
    apiBaseUrl: 'http://127.0.0.1:8000/api/v1',
    authEmulatorHost: '127.0.0.1:9099',
    projectId: 'demo-pharmasentinel-ai',
    refreshInterval: Duration(seconds: 10),
  );

  final AppMode mode;
  final AppEnv env;
  final String apiBaseUrl;
  final String authEmulatorHost;
  final String projectId;
  final String firebaseApiKey;
  final String firebaseAppId;
  final String firebaseMessagingSenderId;
  final String firebaseAuthDomain;
  final String firebaseDatabaseUrl;

  /// How often API mode re-fetches shared data (periodic refresh, not push).
  final Duration refreshInterval;

  bool get isApi => mode == AppMode.api;
  bool get isCloud => isApi && env == AppEnv.cloud;

  /// Stage 13: cloud builds must be configured explicitly – never a silent
  /// fallback to localhost, mock or emulator settings.
  static const apiBaseUrlGiven = bool.hasEnvironment('API_BASE_URL');

  List<String> get configProblems {
    if (!isCloud) return const [];
    final problems = <String>[];
    final uri = Uri.tryParse(apiBaseUrl);
    final local =
        uri != null && (uri.host == '127.0.0.1' || uri.host == 'localhost');
    if (!apiBaseUrlGiven) {
      problems.add('API_BASE_URL was not provided for the cloud build.');
    } else if (uri == null || !uri.hasAuthority) {
      problems.add('API_BASE_URL is not a valid address.');
    } else if (uri.scheme != 'https' && !local) {
      problems.add('API_BASE_URL must use https:// for a public server.');
    }
    if (!hasFirebaseOptions) {
      problems.add('The Firebase project options are incomplete.');
    }
    return problems;
  }

  bool get hasFirebaseOptions =>
      firebaseApiKey.isNotEmpty &&
      firebaseAppId.isNotEmpty &&
      firebaseMessagingSenderId.isNotEmpty &&
      projectId.isNotEmpty &&
      !projectId.startsWith('demo-');

  FirebaseOptions get firebaseOptions => FirebaseOptions(
    apiKey: firebaseApiKey,
    appId: firebaseAppId,
    messagingSenderId: firebaseMessagingSenderId,
    projectId: projectId,
    authDomain: firebaseAuthDomain.isNotEmpty ? firebaseAuthDomain : null,
    databaseURL: firebaseDatabaseUrl.isNotEmpty ? firebaseDatabaseUrl : null,
  );

  String get modeLabel {
    if (isCloud) {
      return 'Cloud Firebase connected — private academic demonstration';
    }
    return isApi
        ? 'Emulator/API mode · local Firebase emulators + FastAPI · shared data'
        : 'Mock mode · offline prototype · data lives in this tab only';
  }
}
