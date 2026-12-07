import 'dart:async';

import 'package:flutter/widgets.dart';

/// Connection state of a live view.
enum LiveConnection { connecting, live, reconnecting, stale }

/// Polls a live endpoint about once per second (Stage 6 synchronisation:
/// scoped short-interval polling through FastAPI – no direct Firebase access).
///
/// * ignores answers whose ``sequence`` is lower than one already shown;
/// * marks the data STALE after [staleAfter] without a successful answer – the
///   UI then stops showing it as live (no invented movement);
/// * stops automatically when disposed (screen closed / page changed).
class LivePoller<T> extends ChangeNotifier {
  LivePoller({
    required this.fetch,
    required this.sequenceOf,
    this.interval = const Duration(seconds: 1),
    this.staleAfter = const Duration(seconds: 5),
  });

  final Future<T> Function() fetch;
  final int Function(T value) sequenceOf;
  final Duration interval;
  final Duration staleAfter;

  T? value;
  Object? lastError;
  DateTime? lastSuccess;
  LiveConnection connection = LiveConnection.connecting;
  Duration? lastLatency;
  Timer? _timer;
  bool _busy = false;
  bool _disposed = false;

  void start() {
    _timer?.cancel();
    unawaited(poll());
    _timer = Timer.periodic(interval, (_) => poll());
  }

  /// Accepts a state that arrived another way (e.g. a command response).
  void offer(T v) {
    final cur = value;
    if (cur == null || sequenceOf(v) >= sequenceOf(cur)) {
      value = v;
      lastSuccess = DateTime.now();
      connection = LiveConnection.live;
      if (!_disposed) notifyListeners();
    }
  }

  Future<void> poll() async {
    if (_busy || _disposed) return;
    _busy = true;
    final t0 = DateTime.now();
    try {
      final v = await fetch();
      lastLatency = DateTime.now().difference(t0);
      lastError = null;
      final cur = value;
      if (cur == null || sequenceOf(v) >= sequenceOf(cur)) {
        value =
            v; // never let an older (out-of-order) answer replace a newer one
      }
      lastSuccess = DateTime.now();
      connection = LiveConnection.live;
    } catch (e) {
      lastError = e;
      final since = lastSuccess == null
          ? null
          : DateTime.now().difference(lastSuccess!);
      connection = since != null && since < staleAfter
          ? LiveConnection.reconnecting
          : LiveConnection.stale;
    } finally {
      _busy = false;
      if (!_disposed) notifyListeners();
    }
  }

  bool get isStale =>
      connection == LiveConnection.stale ||
      (lastSuccess != null &&
          DateTime.now().difference(lastSuccess!) > staleAfter);

  @override
  void dispose() {
    _disposed = true;
    _timer?.cancel();
    super.dispose();
  }
}
