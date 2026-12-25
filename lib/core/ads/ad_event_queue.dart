/// Compatibility value object for old callers. Ad-ID-only events cannot be sent.
class AdEvent {
  final String adId;
  final String eventType;
  final String placementZone;
  final DateTime timestamp;
  int retryCount;
  AdEvent(
      {required this.adId,
      required this.eventType,
      this.placementZone = 'feed',
      DateTime? timestamp,
      this.retryCount = 0})
      : timestamp = timestamp ?? DateTime.now();
  Map<String, dynamic> toJson() =>
      {'ad_id': adId, 'event_type': eventType, 'placement_zone': placementZone};
  @override
  String toString() => 'Undeliverable legacy AdEvent($eventType for $adId)';
}

/// Fail-closed compatibility facade. Runtime tracking uses AdExposureTracker.
class AdEventQueue {
  AdEventQueue._();
  static final instance = AdEventQueue._();
  static const maxRetries = 3;
  static const maxQueueSize = 50;
  int get pendingCount => 0;
  void reset() {}
  void enqueue(
      {required String adId,
      required String eventType,
      String placementZone = 'feed'}) {}
  Future<void> flush() async {}
}
