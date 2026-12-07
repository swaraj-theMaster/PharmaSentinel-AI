import '../core/failures.dart';
import '../mock_data/seed.dart';
import '../models/models.dart';

/// Data entered on the registration form.
class RegistrationRequest {
  const RegistrationRequest({
    required this.displayName,
    required this.email,
    required this.password,
    required this.role,
    required this.details,
  });

  final String displayName;
  final String email;
  final String password;
  final UserRole role;

  /// Role-specific fields (organisation, licence reference, truck, ...).
  final Map<String, String> details;
}

/// Authentication boundary. Stage 1: [MockAuthRepository].
/// Later: Firebase Auth; roles are validated server-side.
abstract interface class AuthRepository {
  Future<AppUser> signIn(String email, String password);

  /// Creates a *pending* account. Never grants the regulator role.
  Future<AppUser> register(RegistrationRequest request);

  /// Mock: no email is ever sent.
  Future<void> requestPasswordReset(String email);

  Future<AppUser> updateProfile(
    String uid, {
    required String displayName,
    String? phone,
  });

  Future<void> signOut();

  /// Re-reads the current state of a user after a demo reset.
  Future<AppUser?> refreshUser(String uid);

  /// Signed-in user from a previous visit (API mode: after a page reload),
  /// or null. The mock has no persistent session.
  Future<AppUser?> restoreSession();

  /// The six pre-seeded identities offered by the demo account picker.
  List<AppUser> get demoAccounts;

  /// Extra demo driver logins for the FIFO allocation demo (Stage 2).
  List<AppUser> get extraDemoAccounts;

  Future<void> resetDemo();
}

class MockAuthRepository implements AuthRepository {
  MockAuthRepository({this.latency = const Duration(milliseconds: 400)}) {
    _reset();
  }

  final Duration latency;
  final Map<String, AppUser> _usersByEmail = {};

  /// In-memory only, never persisted. Registered demo accounts disappear on
  /// reload or reset. Real credentials are handled by Firebase Auth later.
  final Map<String, String> _passwords = {};
  int _counter = 0;

  void _reset() {
    _usersByEmail
      ..clear()
      ..addEntries(_allDemoUsers.map((u) => MapEntry(u.email, u)));
    _passwords
      ..clear()
      ..addEntries(_allDemoUsers.map((u) => MapEntry(u.email, demoPassword)));
    _counter = 0;
  }

  Future<void> _delay() async {
    if (latency > Duration.zero) await Future<void>.delayed(latency);
  }

  static const _allDemoUsers = [...demoUsers, ...extraDemoDrivers];

  @override
  List<AppUser> get demoAccounts => demoUsers;

  @override
  List<AppUser> get extraDemoAccounts => extraDemoDrivers;

  @override
  Future<AppUser> signIn(String email, String password) async {
    await _delay();
    final key = email.trim().toLowerCase();
    final user = _usersByEmail[key];
    if (user == null || _passwords[key] != password) {
      throw const AppFailure(
        'invalid_credentials',
        'The email or password is incorrect. Demo accounts use the password DemoOnly123!',
      );
    }
    if (user.status == AccountStatus.suspended) {
      throw const AppFailure('suspended', 'This account is suspended.');
    }
    return user;
  }

  @override
  Future<AppUser> register(RegistrationRequest request) async {
    await _delay();
    if (request.role == UserRole.regulator) {
      throw const AppFailure(
        'forbidden',
        'Regulator accounts cannot be created through public registration.',
      );
    }
    final key = request.email.trim().toLowerCase();
    if (_usersByEmail.containsKey(key)) {
      throw const AppFailure(
        'conflict',
        'An account with this email already exists.',
        fieldErrors: {'email': 'This email is already registered.'},
      );
    }
    _counter++;
    final user = AppUser(
      uid: 'USR-NEW-${_counter.toString().padLeft(2, '0')}',
      role: request.role,
      displayName: request.displayName.trim(),
      email: key,
      status: AccountStatus.pending,
    );
    _usersByEmail[key] = user;
    _passwords[key] = request.password;
    return user;
  }

  @override
  Future<void> requestPasswordReset(String email) async {
    await _delay();
  }

  @override
  Future<AppUser> updateProfile(
    String uid, {
    required String displayName,
    String? phone,
  }) async {
    await _delay();
    final entry = _usersByEmail.entries.firstWhere(
      (e) => e.value.uid == uid,
      orElse: () => throw const AppFailure('not_found', 'User not found.'),
    );
    final updated = entry.value.copyWith(
      displayName: displayName.trim(),
      phone: phone?.trim(),
    );
    _usersByEmail[entry.key] = updated;
    return updated;
  }

  @override
  Future<void> signOut() async {}

  @override
  Future<AppUser?> refreshUser(String uid) async {
    for (final u in _usersByEmail.values) {
      if (u.uid == uid) return u;
    }
    return null;
  }

  @override
  Future<AppUser?> restoreSession() async => null;

  @override
  Future<void> resetDemo() async => _reset();
}
