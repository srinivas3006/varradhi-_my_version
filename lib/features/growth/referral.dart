import 'dart:async';
import 'dart:convert';
import 'dart:math';
import 'package:crypto/crypto.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:uuid/uuid.dart';
import '../../core/navigation/notification_navigation_gate.dart';
import '../../models/notification_target.dart';
import '../../state/app_state.dart';
import 'growth_api.dart';

String requestHash(String reader, String installation, String token) => sha256
    .convert(utf8.encode(
        'growth:v1:${reader.toLowerCase()}:${installation.toLowerCase()}:$token'))
    .toString();

Json parseInstall(String raw) {
  try {
    final q = Uri.splitQueryString(raw);
    final token = q['growth'];
    final story = q['submission_id'];
    return {
      if (token != null && token.trim().isNotEmpty && token.length <= 1024)
        'token': token,
      if (validId(story)) 'hint': story!.toLowerCase()
    };
  } on FormatException {
    return {};
  }
}

class ReaderClaim {
  ReaderClaim(this.reader, this.data, this.verified);
  final String reader;
  final Json data;
  final bool verified;
  String get story => data['submission_id'] as String;
  String get id => data['referral_id'] as String;
  bool get opened => data['state'] == 'opened';
  int get minimum => number(data['minimum_seconds']);
  bool get needsPhone =>
      data['mobile_verification_required'] != false && !verified;
  bool get active {
    final end = DateTime.tryParse(data['expires_at']?.toString() ?? '');
    return validId(data['submission_id']) &&
        validId(data['referral_id']) &&
        data['campaign_enabled'] == true &&
        data['expired'] == false &&
        minimum >= 1 &&
        minimum <= 86400 &&
        (opened || data['state'] == 'installed') &&
        end != null &&
        end.isAfter(DateTime.now());
  }
}

class PlayGrowth {
  static const channel = MethodChannel('com.varadhi/growth');
  static const storage = FlutterSecureStorage();
  static const key = 'growth.install.v1';
  static const project =
      int.fromEnvironment('GROWTH_PLAY_PROJECT', defaultValue: 730020121705);
  Future<Json> read() async =>
      jsonDecode(await storage.read(key: key) ?? '{}') as Json;
  Future<void> save(Json data) =>
      storage.write(key: key, value: jsonEncode(data));
  Future<String> referrer() async =>
      (await channel
          .invokeMethod<String>('referrer')
          .timeout(const Duration(seconds: 10))) ??
      '';
  Future<String> evidence(String hash) async {
    if (project <= 0) throw const GrowthError('CONFIG');
    final token = await channel.invokeMethod<String>('integrity', {
      'project': project,
      'hash': hash
    }).timeout(const Duration(seconds: 45));
    if (token == null || token.isEmpty || token.length > 16384) {
      throw const GrowthError('INTEGRITY_UNAVAILABLE', status: 503);
    }
    return token;
  }
}

class Referral extends ChangeNotifier with WidgetsBindingObserver {
  Referral(
      {PlayGrowth? play,
      GrowthApi Function()? api,
      void Function(String)? navigate})
      : _play = play ?? PlayGrowth(),
        _api = api ?? (() => GrowthApi()),
        _navigate = navigate ?? openStory;
  static final instance = Referral();
  final PlayGrowth _play;
  final GrowthApi Function() _api;
  final void Function(String) _navigate;
  final _app = AppState.instance;
  ReaderClaim? _claim;
  ReaderClaim? get claim =>
      _epoch == _app.accountEpoch && _app.isLoggedIn ? _claim : null;
  final watch = Stopwatch();
  int _epoch = -1;
  bool _running = false, _again = false, _routed = false, _verified = false;
  String? _reader;
  // A direct App Link owns navigation for this account session only.
  int? _linkEpoch;
  void noteIncomingStory() => _linkEpoch = _app.accountEpoch;
  Timer? _retry;
  int _attempt = 0;
  bool _started = false;
  bool get waiting => _retry?.isActive == true;
  bool get busy => _running;
  static void openStory(String id) {
    if (!validId(id)) return;
    final gate = NotificationNavigationGate.instance;
    if (!gate.hasPendingTarget && !gate.isDispatching) {
      gate.setPendingTarget(
          NotificationTarget.ugc(submissionId: id, action: 'growth'));
    }
  }

  void start() {
    if (_started) return;
    _started = true;
    WidgetsBinding.instance.addObserver(this);
    _app.addListener(_account);
    _account();
  }

  void _account() {
    if (_epoch == _app.accountEpoch) return;
    _epoch = _app.accountEpoch;
    _retry?.cancel();
    _attempt = 0;
    _reader = null;
    _verified = false;
    _routed = false;
    _reset();
    unawaited(refresh());
  }

  void _reset() {
    _claim = null;
    watch
      ..stop()
      ..reset();
    notifyListeners();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed &&
        !_running &&
        _retry?.isActive != true &&
        (_claim != null || _attempt > 0)) {
      unawaited(refresh());
    }
  }

  void _route(String? id) {
    if (_routed || !validId(id) || _linkEpoch == _app.accountEpoch) return;
    _routed = true;
    _navigate(id!);
  }

  void _later([Duration? wait]) {
    if (_attempt >= 3 || !_started) return;
    final delay = wait ?? Duration(seconds: [5, 30, 120][_attempt]);
    _attempt++;
    _retry?.cancel();
    _retry = Timer(delay, refresh);
  }

  Future<void> refresh() async {
    if (_running) {
      _again = true;
      return;
    }
    _running = true;
    watch.stop();
    final api = _api();
    Json? state;
    try {
      state = await _play.read();
      if (state['captured'] != true) {
        String raw;
        try {
          raw = await _play.referrer();
          state['captured'] = true;
        } catch (_) {
          // Play can be unavailable on sideloaded devices. A claim already
          // held by the backend can still be resumed from reader status.
          _later();
          if (!api.current) return;
          raw = '';
        }
        state.addAll(parseInstall(raw));
        state['installation'] ??= const Uuid().v4();
        await _play.save(state);
      }
      if (!api.current) {
        if (!_app.isLoggedIn && state['owner'] != null) {
          state.remove('claim');
          await _play.save(state);
        }
        if (!_app.isLoggedIn &&
            state['owner'] == null &&
            state['hint'] != null) {
          _route(state['hint'] as String?);
        }
        return;
      }
      final me = await api.me();
      if (!api.current || !validId(me['id'])) return;
      final reader = me['id'] as String;
      _reader = reader;
      _verified = me['mobile_verified'] == true;
      if (state['owner'] != null && state['owner'] != reader) {
        state.removeWhere((k, v) => !{'installation', 'captured'}.contains(k));
        await _play.save(state);
      }
      if (!api.current) return;
      if (state['token'] != null && state['owner'] == null) {
        state['owner'] = reader;
        await _play.save(state);
      }
      Json result;
      try {
        result = await api.status();
      } on GrowthError catch (e) {
        if (e.code != 'REFERRAL_NOT_FOUND') rethrow;
        _reset();
        final token = state['token'];
        if (token is! String || state['owner'] != reader || !api.current) {
          return;
        }
        final installation = state['installation'] as String;
        final evidence =
            await _play.evidence(requestHash(reader, installation, token));
        if (!api.current) return;
        result = await api.install({
          'token': token,
          'installation_id': installation,
          'integrity_token': evidence
        });
      }
      if (!api.current ||
          !validId(result['referral_id']) ||
          !validId(result['submission_id'])) {
        return;
      }
      if (state['stopped'] == result['referral_id']) {
        _reset();
        return;
      }
      final hint = state['hint'];
      state.remove('token');
      state.remove('hint');
      // A recovered claim needs no further Play installation attempts.
      _retry?.cancel();
      state['captured'] = true;
      state['owner'] = reader;
      state['claim'] = result;
      await _play.save(state);
      if (!api.current) return;
      _accept(reader, result);
      _attempt = 0;
      if (hint != null && hint != result['submission_id']) {
        _route(hint as String);
      } else if (_claim?.active == true || hint != null) {
        _route(result['submission_id'] as String);
      }
    } on GrowthError catch (e) {
      if (!api.current) return;
      _reset();
      if (e.code == 'ALREADY_ATTRIBUTED' &&
          state != null &&
          state['token'] != null) {
        // Recover the authenticated claim once. Never replay the rejected
        // install if status still reports no referral.
        state.remove('token');
        _route(state.remove('hint') as String?);
        try {
          await _play.save(state);
          _again = true;
        } catch (_) {
          // Do not retry installation with a token we could not clear.
          _again = false;
        }
      } else if (e.transient || e.code == 'CAMPAIGN_INACTIVE') {
        _later(e.retry);
      } else if (state != null &&
          const {
            'INVALID_REFERRAL',
            'SELF_REFERRAL',
            'EXISTING_READER',
            'REFERRAL_EXPIRED',
            'STORY_UNAVAILABLE',
            'MOBILE_INELIGIBLE'
          }.contains(e.code)) {
        state.remove('token');
        _route(state.remove('hint') as String?);
        try {
          await _play.save(state);
        } catch (_) {}
      }
    } catch (_) {
      if (api.current) _reset();
      _later();
    } finally {
      if (state != null &&
          api.current &&
          !_routed &&
          state['hint'] is String &&
          (state['owner'] == null || state['owner'] == _reader)) {
        _route(state['hint'] as String);
      }
      _running = false;
      notifyListeners();
      if (_again) {
        _again = false;
        unawaited(refresh());
      }
    }
  }

  void _accept(String reader, Json data) {
    final next =
        ReaderClaim(reader, data, _verified && data['mobile_verified'] == true);
    if (!next.active) {
      _reset();
      return;
    }
    if (next.id != _claim?.id || !next.opened) {
      watch
        ..stop()
        ..reset();
    }
    _claim = next;
  }

  Future<void> submit(String story, bool Function() visible) async {
    final c = claim;
    if (_running ||
        _retry?.isActive == true ||
        c == null ||
        !c.active ||
        c.story != story ||
        c.reader != _reader ||
        !visible()) {
      return;
    }
    final seconds = min(watch.elapsed.inSeconds, 86400);
    if (c.opened && (seconds < c.minimum || c.needsPhone)) return;
    _running = true;
    watch.stop();
    final api = _api();
    try {
      final result =
          await api.event(c.id, story, seconds: c.opened ? seconds : null);
      if (!api.current) return;
      if (result['referral_id'] != c.id ||
          result['submission_id'] != story ||
          result['state'] == c.data['state']) {
        _reset();
        _later();
        return;
      }
      _accept(c.reader, result);
      final state = await _play.read();
      if (api.current && state['owner'] == c.reader) {
        state['claim'] = result;
        await _play.save(state);
      }
    } on GrowthError catch (e) {
      if (!api.current) return;
      if (e.code == 'MOBILE_VERIFICATION_REQUIRED') {
        _verified = false;
        _claim = ReaderClaim(
            c.reader, {...c.data, 'mobile_verification_required': true}, false);
      } else if (e.code == 'READING_TIME_INCOMPLETE') {
        _later(const Duration(seconds: 3));
      } else {
        _reset();
        if (const {
          'MOBILE_INELIGIBLE',
          'INVALID_REFERRAL',
          'REFERRAL_EXPIRED',
          'STORY_UNAVAILABLE'
        }.contains(e.code)) {
          try {
            final state = await _play.read();
            if (api.current && state['owner'] == c.reader) {
              state['stopped'] = c.id;
              await _play.save(state);
            }
          } catch (_) {}
        }
        if (e.transient ||
            e.code == 'STORY_NOT_OPENED' ||
            e.code == 'CAMPAIGN_INACTIVE') {
          _later(e.retry);
        }
      }
    } catch (_) {
      if (api.current) {
        _reset();
        _later();
      }
    } finally {
      _running = false;
      notifyListeners();
      if (_again) {
        _again = false;
        unawaited(refresh());
      }
    }
  }

  @override
  void dispose() {
    _started = false;
    _app.removeListener(_account);
    WidgetsBinding.instance.removeObserver(this);
    _retry?.cancel();
    super.dispose();
  }
}
