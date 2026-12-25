import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../models/poll.dart';
import 'api_service.dart';

/// Feed deduplication is scoped to this reader's current session. The server's
/// latest vote state is authoritative, including after an admin vote reset.
class PollExposure {
  PollExposure._();
  static final PollExposure instance = PollExposure._();
  static const int maxViews = 2;
  @visibleForTesting
  static const String viewsKey = 'poll_views_v1';
  @visibleForTesting
  static const String votedKey = 'poll_voted_v1';
  String? _context;
  final Set<String> _thisSession = {};
  Future<void>? _loading;

  Future<void> ready() => _loading ??= _removeLegacyState();
  Future<void> _removeLegacyState() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(viewsKey);
    await prefs.remove(votedKey);
  }

  void _checkContext() {
    if (_context != ApiService.pollContextKey) {
      _context = ApiService.pollContextKey;
      _thisSession.clear();
    }
  }

  bool shouldShow(Poll poll) {
    _checkContext();
    if (poll.closed) return false;
    return _thisSession.contains(poll.id) || !poll.hasVoted;
  }

  List<Poll> eligible(Iterable<Poll> polls) => polls.where(shouldShow).toList();
  Future<void> markShown(String id) async {
    _checkContext();
    if (id.isNotEmpty) _thisSession.add(id);
  }

  Future<void> markVoted(String id) => markShown(id);
  @visibleForTesting
  void resetForTest() {
    _thisSession.clear();
    _context = null;
    _loading = null;
  }

  @visibleForTesting
  void newSessionForTest() => resetForTest();
}
