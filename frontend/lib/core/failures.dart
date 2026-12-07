/// A user-facing failure raised by repositories. Mirrors the API error shape
/// `{code, message, fieldErrors?, correlationId}` (blueprint section 19).
class AppFailure implements Exception {
  const AppFailure(
    this.code,
    this.message, {
    this.fieldErrors = const {},
    this.correlationId,
  });

  /// Machine-readable code, e.g. `invalid_credentials`, `forbidden`, `conflict`.
  final String code;

  /// Plain-English message that can be shown to the user.
  final String message;

  final Map<String, String> fieldErrors;

  /// Server correlation ID (API mode) – quote it when reporting a problem.
  final String? correlationId;

  /// True when the request may or may not have reached the server (network
  /// error, timeout, overloaded). A retry must reuse the SAME
  /// `clientRequestId`, so the server can return the original result instead
  /// of doing the work twice.
  bool get outcomeUnknown =>
      code == 'network_error' ||
      code == 'timeout' ||
      code == 'service_unavailable' ||
      code == 'contention';

  @override
  String toString() => 'AppFailure($code): $message';
}
