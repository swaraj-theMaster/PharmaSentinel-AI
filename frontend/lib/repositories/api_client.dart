import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';

import '../core/failures.dart';

/// Returns the current Firebase ID token (refreshing it when asked).
typedef TokenSource = Future<String?> Function({bool forceRefresh});

/// Thin Dio wrapper for the local FastAPI backend (`/api/v1`).
///
/// * Sends `Authorization: Bearer <Firebase ID token>` on every call.
/// * Converts every API error body `{code, message, fieldErrors?,
///   correlationId}` into an [AppFailure] the screens already understand.
/// * On `401 token_expired` it refreshes the token once and retries.
/// * On a network error it retries once. This is safe for mutations because
///   every mutation carries a `clientRequestId`: if the first attempt did
///   reach the server, the retry returns the original result (idempotency).
/// * It never falls back to mock data.
class ApiClient {
  ApiClient({
    required this.baseUrl,
    required this.tokenSource,
    this.onSessionExpired,
    Dio? dio,
  }) : _dio =
           dio ??
           Dio(
             BaseOptions(
               baseUrl: baseUrl,
               connectTimeout: const Duration(seconds: 6),
               receiveTimeout: const Duration(seconds: 90),
               sendTimeout: const Duration(seconds: 30),
               contentType: 'application/json',
               responseType: ResponseType.json,
             ),
           );

  final String baseUrl;
  final TokenSource tokenSource;

  /// Called when the session cannot be refreshed (the user must sign in again).
  final void Function()? onSessionExpired;
  final Dio _dio;

  Future<dynamic> get(
    String path, {
    Map<String, Object?>? query,
    bool nullOn404 = false,
    bool authenticated = true,
  }) => _send(
    'GET',
    path,
    query: query,
    nullOn404: nullOn404,
    authenticated: authenticated,
  );

  Future<dynamic> post(String path, [Object? body]) =>
      _send('POST', path, body: body ?? const {});

  Future<dynamic> patch(String path, [Object? body]) =>
      _send('PATCH', path, body: body ?? const {});

  Future<dynamic> put(String path, [Object? body]) =>
      _send('PUT', path, body: body ?? const {});

  Future<dynamic> delete(String path) => _send('DELETE', path);

  /// multipart/form-data upload (Stage 4 documents) with progress (0.0–1.0).
  /// A fresh [FormData] is built for every attempt because a stream can only
  /// be sent once.
  Future<dynamic> upload(
    String path,
    FormData Function() form, {
    void Function(double progress)? onProgress,
  }) => _send(
    'POST',
    path,
    bodyBuilder: form,
    onSendProgress: onProgress == null
        ? null
        : (sent, total) => onProgress(total > 0 ? sent / total : 0),
    // Uploads may take longer than ordinary requests.
    sendTimeout: const Duration(minutes: 3),
  );

  /// Binary download (document files, QR images, label PDFs) with the same
  /// authentication and error handling as JSON calls.
  Future<(Uint8List, String, String?)> getBytes(String path) async {
    final res = await _send(
      'GET',
      path,
      responseType: ResponseType.bytes,
      fullResponse: true,
    ) as Response<dynamic>;
    final type =
        res.headers.value('content-type') ?? 'application/octet-stream';
    final disposition = res.headers.value('content-disposition') ?? '';
    final match = RegExp(r'filename="([^"]+)"').firstMatch(disposition);
    return (
      Uint8List.fromList((res.data as List).cast<int>()),
      type.split(';').first.trim(),
      match?.group(1),
    );
  }

  Future<dynamic> _send(
    String method,
    String path, {
    Object? body,
    Object Function()? bodyBuilder,
    Map<String, Object?>? query,
    bool nullOn404 = false,
    bool authenticated = true,
    ResponseType? responseType,
    bool fullResponse = false,
    ProgressCallback? onSendProgress,
    Duration? sendTimeout,
  }) async {
    var refreshed = false;
    var networkRetries = 0;
    while (true) {
      final headers = <String, Object>{};
      if (authenticated) {
        final token = await tokenSource(forceRefresh: refreshed);
        if (token == null) {
          throw const AppFailure('unauthenticated', 'Please sign in again.');
        }
        headers['Authorization'] = 'Bearer $token';
      }
      try {
        final res = await _dio.request<dynamic>(
          path,
          data: bodyBuilder != null ? bodyBuilder() : body,
          queryParameters: query?..removeWhere((_, v) => v == null),
          onSendProgress: onSendProgress,
          options: Options(
            method: method,
            headers: headers,
            responseType: responseType,
            sendTimeout: sendTimeout,
          ),
        );
        return fullResponse ? res : res.data;
      } on DioException catch (e) {
        final res = e.response;
        if (res == null) {
          if (networkRetries < 1) {
            networkRetries++;
            continue;
          }
          final timeout =
              e.type == DioExceptionType.receiveTimeout ||
              e.type == DioExceptionType.sendTimeout;
          // Stage 13: the public website must not give local developer instructions.
          final local =
              baseUrl.contains('127.0.0.1') || baseUrl.contains('localhost');
          throw AppFailure(
            timeout ? 'timeout' : 'network_error',
            timeout
                ? 'The server did not answer in time. Your request may still have been '
                      'saved – press the button again: the same request will not be done twice.'
                : local
                ? 'Cannot reach the local API at $baseUrl. Start the services with '
                      r'scripts\start-all.ps1 (or check that the backend window is still open), '
                      'then try again.'
                : 'The PharmaSentinel server is offline right now. This academic demo '
                      'runs only during scheduled demonstration sessions – please try '
                      'again later.',
          );
        }
        final failure = _failureFrom(res);
        if (res.statusCode == 404 && nullOn404) return null;
        if (res.statusCode == 401 && authenticated) {
          if (!refreshed && failure.code == 'token_expired') {
            refreshed = true;
            continue;
          }
          onSessionExpired?.call();
          throw AppFailure(
            failure.code,
            failure.code == 'token_expired'
                ? 'Your sign-in has expired. Please sign in again.'
                : failure.message,
            correlationId: failure.correlationId,
          );
        }
        throw failure;
      }
    }
  }

  static AppFailure _failureFrom(Response<dynamic> res) {
    var data = res.data;
    if (data is List<int>) {
      // Error bodies of binary requests are still JSON.
      try {
        data = jsonDecode(utf8.decode(data));
      } catch (_) {}
    }
    if (data is Map && data['code'] is String) {
      final fields = <String, String>{
        for (final e in ((data['fieldErrors'] as Map?) ?? const {}).entries)
          '${e.key}': '${e.value}',
      };
      return AppFailure(
        data['code'] as String,
        (data['message'] as String?) ?? 'The request failed.',
        fieldErrors: fields,
        correlationId: data['correlationId'] as String?,
      );
    }
    return AppFailure(
      'http_${res.statusCode}',
      'The local API answered with HTTP ${res.statusCode}.',
    );
  }
}
