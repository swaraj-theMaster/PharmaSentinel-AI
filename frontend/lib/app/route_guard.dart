import '../models/models.dart';

/// Route paths used across the app.
abstract final class Routes {
  static const splash = '/';
  static const welcome = '/welcome';
  static const login = '/login';
  static const register = '/register';
  static const forgotPassword = '/forgot-password';
  static const accountStatus = '/account-status';
  static const profile = '/profile';
  static const settings = '/settings';
  static const notifications = '/notifications';
  static const forbidden = '/forbidden';
  static const notFound = '/not-found';

  /// Pages that only make sense when signed out.
  static const publicOnly = {welcome, login, register, forgotPassword};

  /// Pages anyone may see.
  static const open = {splash, notFound};
}

/// The role whose portal a path belongs to, e.g. `/warehouse/x` → warehouse.
UserRole? roleForPath(String path) {
  final segments = Uri.parse(path).pathSegments;
  if (segments.isEmpty) return null;
  return UserRole.fromWire(segments.first);
}

/// Mock route guard (blueprint section 14 / S1-03). Pure function so it can
/// be unit tested. Returns the path to redirect to, or null to allow.
///
/// Later the backend enforces the same rules; this guard is only UX.
String? resolveRedirect({required AppUser? user, required Uri location}) {
  final path = location.path;
  if (Routes.open.contains(path)) return null;

  if (user == null) {
    if (Routes.publicOnly.contains(path)) return null;
    // Remember where the user wanted to go.
    return Uri(
      path: Routes.login,
      queryParameters: {'from': location.toString()},
    ).toString();
  }

  // Signed in: public-only pages bounce to the page originally requested
  // (if this user may open it) or to the right home.
  if (Routes.publicOnly.contains(path)) {
    final from = location.queryParameters['from'];
    if (from != null && from.startsWith('/')) {
      final target = Uri.parse(from);
      if (!Routes.publicOnly.contains(target.path) &&
          target.path != Routes.splash &&
          resolveRedirect(user: user, location: target) == null) {
        return from;
      }
    }
    return homeFor(user);
  }

  // Pending / suspended accounts may only see their status page and (Stage 4)
  // their own application pages below it (upload, own documents).
  if (user.status != AccountStatus.active) {
    return path == Routes.accountStatus ||
            path.startsWith('${Routes.accountStatus}/')
        ? null
        : Routes.accountStatus;
  }

  final role = roleForPath(path);
  if (role != null && role != user.role) {
    return Uri(
      path: Routes.forbidden,
      queryParameters: {'from': path},
    ).toString();
  }
  return null;
}

String homeFor(AppUser user) => user.status == AccountStatus.active
    ? user.role.homePath
    : Routes.accountStatus;
