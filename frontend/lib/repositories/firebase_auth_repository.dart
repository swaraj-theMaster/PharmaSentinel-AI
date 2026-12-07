import 'package:dio/dio.dart';
import 'package:firebase_auth/firebase_auth.dart' as fb;
import 'package:shared_preferences/shared_preferences.dart';

import '../core/app_config.dart';
import '../core/failures.dart';
import '../mock_data/seed.dart' show demoUsers, extraDemoDrivers;
import '../models/json_codec.dart';
import '../models/models.dart';
import 'api_client.dart';
import 'auth_repository.dart';

/// Real (development) authentication against the **Firebase Auth emulator**.
///
/// It uses the emulator's Identity Toolkit REST endpoints directly (the same
/// endpoints the Firebase JS SDK calls), so the app needs no Firebase web
/// configuration file and never contacts a real Google service:
///
/// * sign-in / sign-up → `accounts:signInWithPassword` / `accounts:signUp`
/// * token refresh → `securetoken.googleapis.com/v1/token`
/// * password reset → `accounts:sendOobCode` (the emulator only *logs* the
///   link – see the Emulator UI → Authentication; no email is ever sent)
///
/// The ID token is sent to FastAPI, which verifies it and loads the
/// server-side profile. The role shown in the app comes from `GET /me`, never
/// from the device. The refresh token is kept in browser storage so a page
/// reload restores the session ([restoreSession]).
///
/// A production build would swap this for the official `firebase_auth`
/// package against a real project (not part of Stage 3).
class FirebaseAuthRepository implements AuthRepository {
  FirebaseAuthRepository(this.config, {Dio? dio, SharedPreferences? prefs})
    : _http =
          dio ?? Dio(BaseOptions(connectTimeout: const Duration(seconds: 6))),
      // ignore: prefer_initializing_formals – private fields cannot be named parameters.
      _prefs = prefs {
    api = ApiClient(
      baseUrl: config.apiBaseUrl,
      tokenSource: idToken,
      onSessionExpired: _expire,
    );
  }

  final AppConfig config;
  final Dio _http;
  SharedPreferences? _prefs;
  late final ApiClient api;

  String? _idToken;
  String? _refreshToken;
  DateTime? _expiresAt;
  String? _uid;

  /// Listeners told when the session ends unexpectedly (expired / revoked).
  final List<void Function()> _expiredListeners = [];
  void addSessionExpiredListener(void Function() f) => _expiredListeners.add(f);

  static const _kRefresh = 'pharmasentinel.auth.refreshToken';
  static const _kUid = 'pharmasentinel.auth.uid';
  static const _apiKey = 'demo-local-key'; // the emulator accepts any key

  String get _identity =>
      'http://${config.authEmulatorHost}/identitytoolkit.googleapis.com/v1';
  String get _secureToken =>
      'http://${config.authEmulatorHost}/securetoken.googleapis.com/v1/token';

  Future<SharedPreferences> get _store async =>
      _prefs ??= await SharedPreferences.getInstance();

  // ------------------------------------------------------------------ tokens

  bool get _useSdk => config.isCloud;

  fb.FirebaseAuth get _fbAuth => fb.FirebaseAuth.instance;

  /// Current ID token; refreshed when it expires within a minute (or on demand).
  Future<String?> idToken({bool forceRefresh = false}) async {
    if (_useSdk) {
      final user = _fbAuth.currentUser;
      if (user == null) return null;
      return user.getIdToken(forceRefresh);
    }
    if (_refreshToken == null) return _idToken;
    final soon = DateTime.now().add(const Duration(minutes: 1));
    if (forceRefresh ||
        _idToken == null ||
        (_expiresAt?.isBefore(soon) ?? true)) {
      await _refresh();
    }
    return _idToken;
  }

  Future<void> _refresh() async {
    try {
      final res = await _http.post<Map<String, dynamic>>(
        _secureToken,
        queryParameters: {'key': _apiKey},
        data: {'grant_type': 'refresh_token', 'refresh_token': _refreshToken},
        options: Options(contentType: Headers.formUrlEncodedContentType),
      );
      final j = res.data!;
      _idToken = j['id_token'] as String;
      _refreshToken = j['refresh_token'] as String;
      _uid = j['user_id'] as String? ?? _uid;
      _expiresAt = DateTime.now().add(
        Duration(seconds: int.parse('${j['expires_in'] ?? 3600}')),
      );
      await _persist();
    } on DioException catch (e) {
      if (e.response == null) throw _offline();
      await _clear();
      _expire();
      throw const AppFailure(
        'unauthenticated',
        'Your session has ended. Please sign in again.',
      );
    }
  }

  void _expire() {
    for (final f in List.of(_expiredListeners)) {
      f();
    }
  }

  Future<void> _persist() async {
    final s = await _store;
    await s.setString(_kRefresh, _refreshToken!);
    if (_uid != null) await s.setString(_kUid, _uid!);
  }

  Future<void> _clear() async {
    _idToken = _refreshToken = _uid = null;
    _expiresAt = null;
    final s = await _store;
    await s.remove(_kRefresh);
    await s.remove(_kUid);
  }

  void _accept(Map<String, dynamic> j) {
    _idToken = j['idToken'] as String;
    _refreshToken = j['refreshToken'] as String;
    _uid = j['localId'] as String;
    _expiresAt = DateTime.now().add(
      Duration(seconds: int.parse('${j['expiresIn'] ?? 3600}')),
    );
  }

  AppFailure _offline() => AppFailure(
    'network_error',
    'Cannot reach the Firebase Auth emulator at ${config.authEmulatorHost}. '
        r'Start the services with scripts\start-all.ps1, then try again.',
  );

  Future<Map<String, dynamic>> _identityCall(
    String op,
    Map<String, Object?> body,
  ) async {
    try {
      final res = await _http.post<Map<String, dynamic>>(
        '$_identity/$op',
        queryParameters: {'key': _apiKey},
        data: {...body, 'returnSecureToken': true},
      );
      return res.data!;
    } on DioException catch (e) {
      if (e.response == null) throw _offline();
      final msg = '${(e.response!.data as Map?)?['error']?['message'] ?? ''}';
      throw _authFailure(msg);
    }
  }

  static AppFailure _authFailure(String msg) {
    if (msg.startsWith('INVALID_LOGIN_CREDENTIALS') ||
        msg.startsWith('EMAIL_NOT_FOUND') ||
        msg.startsWith('INVALID_PASSWORD')) {
      return const AppFailure(
        'invalid_credentials',
        'The email or password is incorrect. Demo accounts use the password DemoOnly123!',
      );
    }
    if (msg.startsWith('USER_DISABLED')) {
      return const AppFailure('suspended', 'This account is suspended.');
    }
    if (msg.startsWith('EMAIL_EXISTS')) {
      return const AppFailure(
        'conflict',
        'An account with this email already exists.',
        fieldErrors: {'email': 'This email is already registered.'},
      );
    }
    if (msg.startsWith('WEAK_PASSWORD')) {
      return const AppFailure(
        'validation_failed',
        'Choose a stronger password (at least 6 characters).',
        fieldErrors: {'password': 'At least 6 characters.'},
      );
    }
    if (msg.startsWith('INVALID_EMAIL')) {
      return const AppFailure(
        'validation_failed',
        'Enter a valid email address.',
        fieldErrors: {'email': 'Enter a valid email address.'},
      );
    }
    return AppFailure('auth_error', 'Sign-in failed ($msg).');
  }

  Future<AppUser> _me() async =>
      appUserFromJson(await api.get('/me') as Map<String, dynamic>);

  // ------------------------------------------------------------------ AuthRepository

  @override
  List<AppUser> get demoAccounts => _useSdk ? const [] : demoUsers;

  @override
  List<AppUser> get extraDemoAccounts => _useSdk ? const [] : extraDemoDrivers;

  Future<void> sendEmailVerification() async {
    if (!_useSdk) return;
    final user = _fbAuth.currentUser;
    if (user != null && !user.emailVerified) {
      await user.sendEmailVerification();
    }
  }

  Future<bool> reloadEmailVerified() async {
    if (!_useSdk) return true;
    final user = _fbAuth.currentUser;
    if (user == null) return false;
    await user.reload();
    return _fbAuth.currentUser?.emailVerified ?? false;
  }

  @override
  Future<AppUser?> restoreSession() async {
    if (_useSdk) {
      var user = _fbAuth.currentUser;
      user ??= await _fbAuth.authStateChanges().first.timeout(
        const Duration(seconds: 2),
        onTimeout: () => null,
      );
      if (user == null) return null;
      try {
        await user.getIdToken(true);
        final appUser = await _me();
        if (appUser.status == AccountStatus.suspended) {
          await _fbAuth.signOut();
          return null;
        }
        return appUser;
      } on AppFailure catch (e) {
        if (e.outcomeUnknown) rethrow;
        if (e.code == 'email_unverified') rethrow;
        await _fbAuth.signOut();
        return null;
      }
    }
    final s = await _store;
    _refreshToken = s.getString(_kRefresh);
    _uid = s.getString(_kUid);
    if (_refreshToken == null) return null;
    try {
      await _refresh();
      final user = await _me();
      if (user.status == AccountStatus.suspended) {
        await _clear();
        return null;
      }
      return user;
    } on AppFailure catch (e) {
      if (e.outcomeUnknown) rethrow; // services not running: show the error
      await _clear();
      return null;
    }
  }

  static AppFailure _verifyFirst(
    String email, {
    required bool resent,
  }) => AppFailure(
    'email_unverified',
    '${resent ? 'This email address is not verified yet. We sent a new verification link' : 'Account created. We sent a verification link'} '
        'to $email. Open the link in that email, then come back to '
        '"Create account" and submit the same email and password again to '
        'finish your registration. A regulator then reviews your account.',
  );

  static AppFailure _sdkAuthFailure(fb.FirebaseAuthException e) {
    switch (e.code) {
      case 'invalid-credential':
      case 'user-not-found':
      case 'wrong-password':
        return const AppFailure(
          'invalid_credentials',
          'The email or password is incorrect.',
        );
      case 'user-disabled':
        return const AppFailure('suspended', 'This account is suspended.');
      case 'email-already-in-use':
        return const AppFailure(
          'conflict',
          'An account with this email already exists.',
          fieldErrors: {'email': 'This email is already registered.'},
        );
      case 'weak-password':
        return const AppFailure(
          'validation_failed',
          'Choose a stronger password (at least 6 characters).',
          fieldErrors: {'password': 'At least 6 characters.'},
        );
      case 'invalid-email':
        return const AppFailure(
          'validation_failed',
          'Enter a valid email address.',
          fieldErrors: {'email': 'Enter a valid email address.'},
        );
      case 'network-request-failed':
        return const AppFailure(
          'network_error',
          'Cannot reach Firebase Authentication. Check your internet connection.',
        );
      default:
        return AppFailure('auth_error', 'Sign-in failed (${e.code}).');
    }
  }

  @override
  Future<AppUser> signIn(String email, String password) async {
    if (_useSdk) {
      try {
        await _fbAuth.signInWithEmailAndPassword(
          email: email.trim().toLowerCase(),
          password: password,
        );
      } on fb.FirebaseAuthException catch (e) {
        throw _sdkAuthFailure(e);
      }
      try {
        final user = await _me();
        if (user.status == AccountStatus.suspended) {
          throw const AppFailure('suspended', 'This account is suspended.');
        }
        return user;
      } on AppFailure catch (e) {
        if (e.code != 'email_unverified') {
          await _fbAuth.signOut();
        }
        rethrow;
      }
    }
    _accept(
      await _identityCall('accounts:signInWithPassword', {
        'email': email.trim().toLowerCase(),
        'password': password,
      }),
    );
    try {
      final user = await _me();
      if (user.status == AccountStatus.suspended) {
        throw const AppFailure('suspended', 'This account is suspended.');
      }
      await _persist();
      return user;
    } on AppFailure catch (e) {
      await _clear();
      if (e.code == 'profile_missing') {
        throw const AppFailure(
          'profile_missing',
          'This login has no PharmaSentinel profile yet (registration was not finished). '
              'Open "Create account" and register again with the same email and password.',
        );
      }
      if (e.code == 'account_suspended') {
        throw const AppFailure('suspended', 'This account is suspended.');
      }
      rethrow;
    }
  }

  @override
  Future<AppUser> register(RegistrationRequest request) async {
    if (request.role == UserRole.regulator) {
      throw const AppFailure(
        'forbidden',
        'Regulator accounts cannot be created through public registration.',
      );
    }
    final email = request.email.trim().toLowerCase();
    if (_useSdk) {
      try {
        await _fbAuth.createUserWithEmailAndPassword(
          email: email,
          password: request.password,
        );
        await _fbAuth.currentUser?.updateDisplayName(
          request.displayName.trim(),
        );
        // Stage 13: the server creates the application profile only for a
        // VERIFIED email. Send the link and finish after verification.
        await sendEmailVerification();
        await _fbAuth.signOut();
        throw _verifyFirst(email, resent: false);
      } on fb.FirebaseAuthException catch (e) {
        final mapped = _sdkAuthFailure(e);
        if (mapped.code != 'conflict') throw mapped;
        try {
          await _fbAuth.signInWithEmailAndPassword(
            email: email,
            password: request.password,
          );
        } on fb.FirebaseAuthException catch (inner) {
          throw _sdkAuthFailure(inner);
        }
        if (!await reloadEmailVerified()) {
          await sendEmailVerification();
          await _fbAuth.signOut();
          throw _verifyFirst(email, resent: true);
        }
        await _fbAuth.currentUser?.getIdToken(true); // token now says verified
        var profileExists = true;
        try {
          await _me();
        } on AppFailure catch (inner) {
          if (inner.code != 'profile_missing') {
            await _fbAuth.signOut();
            rethrow;
          }
          profileExists = false;
        }
        if (profileExists) {
          await _fbAuth.signOut();
          throw mapped;
        }
      }
      final json = await api.post('/users/register', {
        'displayName': request.displayName.trim(),
        'role': request.role.wire,
        'phone': request.details['phone'],
        'details': request.details,
      });
      return appUserFromJson(json as Map<String, dynamic>);
    }
    try {
      _accept(
        await _identityCall('accounts:signUp', {
          'email': email,
          'password': request.password,
          'displayName': request.displayName.trim(),
        }),
      );
    } on AppFailure catch (e) {
      if (e.code != 'conflict') rethrow;
      // The login exists. If its profile is missing (an interrupted earlier
      // registration) and the password matches, finish that registration.
      _accept(
        await _identityCall('accounts:signInWithPassword', {
          'email': email,
          'password': request.password,
        }),
      );
      var profileExists = true;
      try {
        await _me();
      } on AppFailure catch (inner) {
        if (inner.code != 'profile_missing') {
          await _clear();
          rethrow;
        }
        profileExists = false;
      }
      if (profileExists) {
        await _clear();
        rethrow; // a complete account already exists → "already registered"
      }
    }
    try {
      final json = await api.post('/users/register', {
        'displayName': request.displayName.trim(),
        'role': request.role.wire,
        'phone': request.details['phone'],
        'details': request.details,
      });
      await _persist();
      return appUserFromJson(json as Map<String, dynamic>);
    } on AppFailure {
      // The login exists without a profile; it has no privileges. Retrying
      // registration with the same email + password completes it.
      await _clear();
      rethrow;
    }
  }

  @override
  Future<void> requestPasswordReset(String email) async {
    if (_useSdk) {
      try {
        await _fbAuth
            .sendPasswordResetEmail(email: email.trim().toLowerCase())
            .timeout(const Duration(seconds: 20));
      } on fb.FirebaseAuthException catch (e) {
        if (e.code == 'network-request-failed' ||
            e.code == 'too-many-requests' ||
            e.code == 'invalid-email') {
          throw _sdkAuthFailure(e);
        }
      } catch (e) {
        if (e.toString().contains('TimeoutException')) {
          throw const AppFailure(
            'timeout',
            'The password-reset request timed out. Please check your connection and try again.',
          );
        }
      }
      return;
    }
    try {
      await _http.post<Map<String, dynamic>>(
        '$_identity/accounts:sendOobCode',
        queryParameters: {'key': _apiKey},
        data: {
          'requestType': 'PASSWORD_RESET',
          'email': email.trim().toLowerCase(),
        },
      );
    } on DioException catch (e) {
      if (e.response == null) throw _offline();
      // Unknown emails are not revealed (same message either way).
    }
  }

  @override
  Future<AppUser> updateProfile(
    String uid, {
    required String displayName,
    String? phone,
  }) async {
    final json = await api.patch('/me', {
      'displayName': displayName.trim(),
      'phone': phone?.trim(),
    });
    return appUserFromJson(json as Map<String, dynamic>);
  }

  @override
  Future<void> signOut() async {
    if (_useSdk) {
      await _fbAuth.signOut();
      return;
    }
    await _clear();
  }

  @override
  Future<AppUser?> refreshUser(String uid) async {
    if (_useSdk) {
      if (_fbAuth.currentUser == null) return null;
      return _me();
    }
    if (_refreshToken == null) return null;
    return _me();
  }

  @override
  Future<void> resetDemo() async => throw const AppFailure(
    'not_supported',
    'In Emulator/API mode the shared database can only be reset by a developer on this '
        r'computer: run scripts\reset-demo-data.ps1. This protects every other session.',
  );
}
