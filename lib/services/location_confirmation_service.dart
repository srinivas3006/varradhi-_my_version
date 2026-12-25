import 'dart:convert';
import 'package:crypto/crypto.dart';
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../models/location_model.dart';
import '../models/news_home.dart';
import '../providers/location_provider.dart';
import '../repositories/location_repository.dart';
import '../screens/location_selection_screen.dart';
import '../state/app_state.dart';
import 'api_service.dart';

enum HomeDecision { keep, restore, confirm, choose, select }

HomeDecision decideHome(NewsHome? account, NewsHome guest) {
  if (account == null) {
    return guest.empty
        ? HomeDecision.select
        : guest.confirmed
            ? HomeDecision.keep
            : HomeDecision.confirm;
  }
  if (account.empty && guest.empty) return HomeDecision.select;
  if (account.confirmed &&
      (guest.empty || account.same(guest) || account.level == 'state')) {
    return HomeDecision.restore;
  }
  if (!account.empty && !guest.empty && !account.same(guest)) {
    return HomeDecision.choose;
  }
  return HomeDecision.confirm;
}

class LocationConfirmationService {
  static bool _showing = false;
  static String _key(AppState app, NewsHome? account, NewsHome guest) {
    final pair = [
      app.isLoggedIn ? app.userId ?? app.sessionId : 'guest',
      account?.identity,
      account?.confirmed,
      guest.identity,
      guest.confirmed
    ];
    return 'locationDecision_${sha256.convert(utf8.encode(jsonEncode(pair)))}';
  }

  static Future<void> rememberAccountChoice() async {
    final app = AppState.instance;
    if (!app.isLoggedIn ||
        app.accountHome?.confirmed != true ||
        (app.userId ?? app.sessionId) == null) {
      return;
    }
    final key = _key(app, app.accountHome, app.guestHome);
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setInt(key, -1);
    } catch (_) {}
  }

  static Future<LocationSearchResult?> _resolve(NewsHome home) async {
    final name = home.value(home.level);
    if (name.isEmpty) return null;
    final type = LocationLevel.parse(home.level);
    if (home.id.isNotEmpty) {
      return LocationSearchResult(
          type: type,
          id: home.id,
          nameEn: name,
          state: home.value('state'),
          district: home.value('district'),
          subdistrict: home.value('subdistrict'));
    }
    // A legacy name alone is never enough. Require a unique directory match
    // within the displayed parent hierarchy or let the reader pick again.
    final rows = await ApiService.instance.searchLocations(name);
    String norm(String s) => s.trim().toLowerCase();
    final matches = rows
        .whereType<Map>()
        .map((row) =>
            LocationSearchResult.fromJson(Map<String, dynamic>.from(row)))
        .where((r) =>
            r.type == type &&
            r.id.isNotEmpty &&
            [norm(r.nameEn), norm(r.nameTe)].contains(norm(name)) &&
            (type == LocationLevel.state ||
                (r.state.isNotEmpty &&
                    norm(r.state) == norm(home.value('state')))) &&
            (type.index <= LocationLevel.district.index ||
                (r.district.isNotEmpty &&
                    norm(r.district) == norm(home.value('district')))) &&
            (type != LocationLevel.village ||
                (r.subdistrict.isNotEmpty &&
                    norm(r.subdistrict) == norm(home.value('subdistrict')))))
        .toList();
    return matches.length == 1 ? matches.single : null;
  }

  static Future<bool> offer(BuildContext context) async {
    if (_showing || ModalRoute.of(context)?.isCurrent != true) return false;
    final app = AppState.instance;
    final epoch = app.accountEpoch;
    bool current() =>
        context.mounted && epoch == app.accountEpoch && !app.loggingOut;
    _showing = true;
    try {
      if (app.isLoggedIn && app.accountHome == null) {
        await ApiService.instance.restoreHomeLocation();
      }
      if (!current() || (app.isLoggedIn && app.accountHome == null)) {
        return false;
      }
      final account = app.isLoggedIn ? app.accountHome : null;
      final guest = app.guestHome;
      final decision = decideHome(account, guest);
      final prefs = await SharedPreferences.getInstance();
      if (!current() ||
          !context.mounted ||
          ModalRoute.of(context)?.isCurrent != true) {
        return false;
      }
      final key = _key(app, account, guest);
      final last = prefs.getInt(key) ?? 0;
      if (decision == HomeDecision.keep) return false;
      if (decision == HomeDecision.restore ||
          (last == -1 && account?.confirmed == true)) {
        if (account != null &&
            account.label.isNotEmpty &&
            (!app.activeHome.same(account) || !app.locationConfirmed)) {
          app.useHome(account);
          return true;
        }
        return false;
      }
      if (last > 0 &&
          DateTime.now().difference(DateTime.fromMillisecondsSinceEpoch(last)) <
              const Duration(days: 3)) {
        return false;
      }
      final te = app.showsTeluguPlaceNames;
      String tr(String en, String tel) => te ? tel : en;
      final options = <String, NewsHome>{
        if (account != null && !account.empty) 'account': account,
        if (!guest.empty && (account == null || !account.same(guest)))
          'guest': guest,
      };
      final choice = await showDialog<String>(
          context: context,
          builder: (ctx) => AlertDialog(
              scrollable: true,
              title: Text(decision == HomeDecision.choose
                  ? tr('Choose your news location',
                      'మీ వార్తల ప్రాంతాన్ని ఎంచుకోండి')
                  : tr('Confirm your news location',
                      'మీ వార్తల ప్రాంతాన్ని నిర్ధారించండి')),
              content: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(tr('Choose where you want local news and alerts.',
                        'స్థానిక వార్తలు, నోటిఫికేషన్ల కోసం ప్రాంతాన్ని ఎంచుకోండి.')),
                    for (final entry in options.entries)
                      Padding(
                          padding: const EdgeInsets.only(top: 12),
                          child: OutlinedButton(
                              onPressed: () => Navigator.pop(ctx, entry.key),
                              child: Text(
                                  '${entry.key == "account" ? tr("Use account location", "ఖాతా ప్రాంతం") : account == null ? tr("Confirm location", "నిర్ధారించండి") : tr("Use device location", "ఫోన్‌లోని ప్రాంతం")}\n${entry.value.label}',
                                  textAlign: TextAlign.center))),
                    TextButton(
                        onPressed: () => Navigator.pop(ctx, 'picker'),
                        child: Text(tr('Choose another location',
                            'మరో ప్రాంతాన్ని ఎంచుకోండి'))),
                    TextButton(
                        onPressed: () => Navigator.pop(ctx),
                        child: Text(
                            tr('Remind me later', 'తర్వాత గుర్తు చేయండి'))),
                  ])));
      if (!current() || key != _key(app, app.accountHome, app.guestHome)) {
        return false;
      }
      if (choice == null) {
        await prefs.setInt(key, DateTime.now().millisecondsSinceEpoch);
        return false;
      }
      final selected = options[choice];
      if (choice == 'account' && account != null && account.confirmed) {
        app.useHome(account);
        await rememberAccountChoice();
        return true;
      }
      if (selected != null) {
        final result = await _resolve(selected);
        if (!current()) return false;
        if (result != null) {
          final provider = LocationProvider(repository: LocationRepository());
          try {
            if (await provider.apply(result)) return true;
          } finally {
            provider.dispose();
          }
        }
      }
      if (!current() || !context.mounted) return false;
      return await Navigator.push<bool>(
              context,
              MaterialPageRoute(
                  builder: (_) => const LocationSelectionScreen())) ==
          true;
    } finally {
      _showing = false;
    }
  }
}
