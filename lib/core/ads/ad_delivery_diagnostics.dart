import 'package:flutter/foundation.dart';

/// Development-only, bounded decision breadcrumbs. No identifiers for readers,
/// URLs, auth, payload bodies, storage writes or commercial event mutations.
class AdDeliveryDiagnostics {
  static final _entries = <Map<String, Object?>>[];
  static int _sequence = 0;
  static List<Map<String, Object?>> get snapshot => List.unmodifiable(_entries);
  static String? _code(String? value) =>
      value != null && RegExp(r'^[a-zA-Z0-9_:-]{1,80}$').hasMatch(value)
          ? value
          : null;
  static int? begin(
      {required String placement,
      String? host,
      required int generation,
      int? contentIndex}) {
    if (!kDebugMode) return null;
    final id = ++_sequence;
    record(
        stage: 'request',
        requestId: id,
        placement: placement,
        host: host,
        generation: generation,
        contentIndex: contentIndex);
    return id;
  }

  static void record(
      {required String stage,
      int? requestId,
      String? placement,
      String? host,
      int? generation,
      int? contentIndex,
      String? outcome,
      String? reason,
      String? format,
      int? httpStatus,
      int? returned,
      int? accepted,
      bool? coalesced}) {
    if (!kDebugMode) return;
    _entries.add(Map.unmodifiable({
      'at': DateTime.now().toUtc().toIso8601String(),
      'stage': _code(stage),
      if (requestId != null) 'request_id': requestId,
      if (placement != null) 'placement': _code(placement),
      if (host != null) 'host': _code(host),
      if (generation != null) 'generation': generation,
      if (contentIndex != null) 'content_index': contentIndex,
      if (outcome != null) 'outcome': _code(outcome),
      if (_code(reason) != null) 'server_reason': _code(reason),
      if (format != null) 'format': _code(format),
      if (httpStatus != null) 'http_status': httpStatus,
      if (returned != null) 'returned': returned,
      if (accepted != null) 'accepted': accepted,
      if (coalesced != null) 'inflight_coalesced': coalesced,
    }));
    if (_entries.length > 200) _entries.removeAt(0);
  }

  static void clear() {
    if (!kDebugMode) return;
    _entries.clear();
  }
}
