/// The app's notion of "now".
///
/// * Mock mode: a fixed instant, 28 Nov 2026 10:00 IST (04:30 UTC), so mock
///   data, expiry warnings, relative times and tests are fully deterministic.
/// * API mode (Stage 3): synchronised with the server clock
///   (`GET /system/status`), because the server – not the device – decides
///   every stored timestamp.
abstract final class DemoClock {
  static final DateTime fixed = DateTime.utc(2026, 11, 28, 4, 30);

  static Duration? _serverOffset;

  static DateTime get now => _serverOffset == null
      ? fixed
      : DateTime.now().toUtc().add(_serverOffset!);

  /// Follow the server's clock (API mode).
  static void syncToServer(DateTime serverNow) {
    _serverOffset = serverNow.toUtc().difference(DateTime.now().toUtc());
  }

  /// Back to the frozen demo instant (mock mode, tests).
  static void useFixed() => _serverOffset = null;

  static bool get isServerSynced => _serverOffset != null;
}
