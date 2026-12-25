import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

/// A platform hint only. Unknown connectivity always permits a request.
class NewsConnection {
  static const _channel = MethodChannel('com.varadhi/news_connection');
  static final online = ValueNotifier<bool?>(null);
  static int _revision = 0;

  static Future<void> start() async {
    _channel.setMethodCallHandler((call) async {
      if (call.method == 'changed' && call.arguments is bool) {
        _revision++;
        online.value = call.arguments as bool;
      }
    });
    final revision = ++_revision;
    try {
      final current = await _channel.invokeMethod<bool>('current');
      if (revision == _revision) online.value = current;
    } on MissingPluginException {
      // Other platforms use resume and bounded retries.
    } on PlatformException {
      if (revision == _revision) online.value = null;
    }
  }
}

/// One recovery schedule per Home endpoint. Only a failed first page is
/// retried. Backgrounding pauses timers and a successful load clears them.
class NewsRecovery {
  NewsRecovery(this.reload) {
    NewsConnection.online.addListener(_changed);
  }
  final VoidCallback reload;
  Timer? _timer;
  bool _pending = false;
  bool _paused = false;
  int _attempt = 0;
  DateTime? _after;
  static const _delays = [3, 10, 30];

  void reset() {
    _timer?.cancel();
    _pending = false;
    _after = null;
    _attempt = 0;
  }

  void loading() {
    _timer?.cancel();
    _pending = false;
  }

  void failed({Duration? cooldown}) {
    _pending = true;
    _after = cooldown == null ? null : DateTime.now().add(cooldown);
    if (_attempt < _delays.length) {
      _schedule(Duration(seconds: _delays[_attempt++]));
    }
  }

  void pause() {
    _paused = true;
    _timer?.cancel();
  }

  void resume() {
    _paused = false;
    _schedule(Duration.zero);
  }

  void _changed() {
    if (NewsConnection.online.value == true) {
      _schedule(const Duration(milliseconds: 350));
    }
  }

  void _schedule(Duration delay) {
    if (!_pending || _paused) return;
    _timer?.cancel();
    final wait = _after?.difference(DateTime.now());
    _timer = Timer(wait != null && wait > delay ? wait : delay, () {
      if (!_pending || _paused) return;
      _pending = false;
      reload();
    });
  }

  void dispose() {
    reset();
    NewsConnection.online.removeListener(_changed);
  }
}
