import 'package:flutter_test/flutter_test.dart';
import 'package:pharmasentinel_ai/app/route_guard.dart';
import 'package:pharmasentinel_ai/mock_data/seed.dart';
import 'package:pharmasentinel_ai/models/models.dart';

AppUser userFor(UserRole role) => demoUsers.firstWhere((u) => u.role == role);

String? redirect(AppUser? user, String location) =>
    resolveRedirect(user: user, location: Uri.parse(location));

void main() {
  group('Signed out', () {
    test('public pages are allowed', () {
      for (final p in [
        '/',
        '/welcome',
        '/login',
        '/register',
        '/forgot-password',
        '/not-found',
      ]) {
        expect(redirect(null, p), isNull, reason: p);
      }
    });

    test('protected pages redirect to login and remember the target', () {
      final r = redirect(null, '/manufacturer/dashboard');
      expect(r, startsWith('/login'));
      expect(Uri.parse(r!).queryParameters['from'], '/manufacturer/dashboard');
      expect(redirect(null, '/profile'), startsWith('/login'));
      expect(redirect(null, '/regulator/alerts'), startsWith('/login'));
    });
  });

  group('Signed in', () {
    test('each role can open its own portal', () {
      for (final role in UserRole.values) {
        expect(
          redirect(userFor(role), role.homePath),
          isNull,
          reason: role.wire,
        );
        expect(redirect(userFor(role), '/${role.wire}/alerts'), isNull);
      }
    });

    test('each role is denied every other role portal', () {
      for (final role in UserRole.values) {
        for (final other in UserRole.values.where((r) => r != role)) {
          final r = redirect(userFor(role), other.homePath);
          expect(
            r,
            startsWith('/forbidden'),
            reason: '${role.wire} -> ${other.wire}',
          );
        }
      }
    });

    test('public-only pages bounce to the role home', () {
      final u = userFor(UserRole.warehouse);
      expect(redirect(u, '/login'), '/warehouse/dashboard');
      expect(redirect(u, '/welcome'), '/warehouse/dashboard');
    });

    test('login returns to the remembered page only if allowed', () {
      final u = userFor(UserRole.pharmacy);
      expect(
        redirect(u, '/login?from=%2Fpharmacy%2Finventory'),
        '/pharmacy/inventory',
      );
      expect(
        redirect(u, '/login?from=%2Fregulator%2Falerts'),
        '/pharmacy/dashboard',
      );
      expect(
        redirect(u, '/login?from=https%3A%2F%2Fevil.example'),
        '/pharmacy/dashboard',
      );
    });

    test('common pages are open to every role', () {
      for (final role in UserRole.values) {
        for (final p in ['/profile', '/settings', '/notifications']) {
          expect(redirect(userFor(role), p), isNull);
        }
      }
    });

    test('pending accounts only see account status', () {
      const pending = AppUser(
        uid: 'X',
        role: UserRole.distributor,
        displayName: 'New',
        email: 'new@example.com',
        status: AccountStatus.pending,
      );
      expect(redirect(pending, '/distributor/dashboard'), '/account-status');
      expect(redirect(pending, '/profile'), '/account-status');
      expect(redirect(pending, '/account-status'), isNull);
      expect(homeFor(pending), '/account-status');
    });

    test('Stage 4: pending accounts may open their own application pages', () {
      const pending = AppUser(
        uid: 'X',
        role: UserRole.manufacturer,
        displayName: 'New',
        email: 'new@example.com',
        status: AccountStatus.pending,
      );
      expect(redirect(pending, '/account-status/upload'), isNull);
      expect(redirect(pending, '/account-status/documents/DOC-08'), isNull);
      expect(redirect(pending, '/manufacturer/documents'), '/account-status');
      expect(redirect(pending, '/regulator/applications'), '/account-status');
      expect(redirect(pending, '/account-statusX'), '/account-status');
    });
  });

  test('regulator is never publicly registrable', () {
    expect(UserRole.publiclyRegistrable, isNot(contains(UserRole.regulator)));
    expect(UserRole.publiclyRegistrable.length, 5);
  });
}
