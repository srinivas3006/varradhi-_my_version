import 'dart:async';

import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';
import '../services/api_service.dart';
import '../services/notification_service.dart';
import '../state/app_state.dart';
import '../theme/app_theme.dart';
import 'account_login_screen.dart';

class NotificationSettingsScreen extends StatefulWidget {
  const NotificationSettingsScreen({super.key});

  @override
  State<NotificationSettingsScreen> createState() =>
      _NotificationSettingsScreenState();
}

class _NotificationSettingsScreenState
    extends State<NotificationSettingsScreen> {
  bool _isLoading = true;
  final _confirmed = <String, Object>{
    'enabled': AppState.instance.pushNotificationsEnabled,
    'content_language': 'te',
    'breaking_news': true,
    'live_news': true,
    'local_news': true,
    'sports': true,
    'politics': true,
    'entertainment': true,
    'business': true,
  };
  final _pending = <String, Object>{};
  final _revisions = <String, int>{};
  T _value<T>(String field) => (_pending[field] ?? _confirmed[field]) as T;
  bool get _enabled => _value<bool>('enabled');
  String _quietHoursStart = '22:00:00';
  String _quietHoursEnd = '06:00:00';

  // Shown as the backend reports them; never sent, so its defaults decide.
  int? _maxPerHour;
  int? _maxPerDay;

  @override
  void initState() {
    super.initState();
    _loadPreferences();
  }

  Future<void> _loadPreferences() async {
    if (!AppState.instance.isLoggedIn) {
      setState(() => _isLoading = false);
      return;
    }

    setState(() {
      _isLoading = true;
    });

    try {
      final prefs = await ApiService.instance.getNotificationPreferences();
      if (prefs != null && mounted) {
        setState(() {
          for (final field in _confirmed.keys.toList()) {
            final value = prefs[field];
            if (field == 'content_language') {
              if (value == 'en' || value == 'te') _confirmed[field] = value;
            } else if (value is bool) {
              _confirmed[field] = value;
            }
          }
          _confirmed['enabled'] = _confirmed['enabled'] == true &&
              AppState.instance.pushNotificationsEnabled;
          _quietHoursStart =
              prefs['quiet_hours_start']?.toString() ?? '22:00:00';
          _quietHoursEnd = prefs['quiet_hours_end']?.toString() ?? '06:00:00';
          _maxPerHour =
              prefs['max_per_hour'] is int ? prefs['max_per_hour'] : null;
          _maxPerDay =
              prefs['max_per_day'] is int ? prefs['max_per_day'] : null;
        });
      }
    } catch (e) {
      debugPrint('Failed to load notification preferences: $e');
    } finally {
      if (mounted) setState(() => _isLoading = false);
    }
  }

  Future<void> _savePreference(String field, Object value) async {
    final app = AppState.instance;
    if (!app.isLoggedIn || _value<Object>(field) == value) return;
    final revision = (_revisions[field] ?? 0) + 1;
    setState(() {
      _revisions[field] = revision;
      _pending[field] = value;
    });
    HapticFeedback.lightImpact();

    final session = app.sessionId;
    final user = app.userId;
    final success =
        await ApiService.instance.updateNotificationPreferences({field: value});
    if (!app.isLoggedIn || app.sessionId != session || app.userId != user) {
      return;
    }
    if (success) {
      _confirmed[field] = value;
      if (field == 'enabled') {
        unawaited(NotificationService.instance
            .setPushEnabled(value as bool, syncAccount: false));
      }
    }
    if (!mounted || _revisions[field] != revision) return;
    setState(() => _pending.remove(field));
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(success
            ? 'నోటిఫికేషన్ సెట్టింగ్‌లు నవీకరించబడ్డాయి'
            : 'సెట్టింగ్‌లు సేవ్ కాలేదు. మళ్లీ ప్రయత్నించండి.'),
        backgroundColor: success ? Colors.green.shade700 : AppColors.primary,
        behavior: SnackBarBehavior.floating,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final bgColor = Theme.of(context).scaffoldBackgroundColor;

    return Scaffold(
      backgroundColor: bgColor,
      appBar: AppBar(
        backgroundColor: bgColor,
        elevation: 0,
        surfaceTintColor: Colors.transparent,
        leading: IconButton(
          icon: Icon(Icons.arrow_back_ios_new_rounded,
              color: isDark ? Colors.white : Colors.black87),
          onPressed: () => Navigator.pop(context),
        ),
        title: Text(
          'నోటిఫికేషన్ సెట్టింగ్‌లు',
          style: TextStyle(
            color: isDark ? Colors.white : Colors.black87,
            fontWeight: FontWeight.bold,
            fontSize: 20,
          ),
        ),
      ),
      body: _buildContent(isDark),
    );
  }

  Widget _buildContent(bool isDark) {
    if (!AppState.instance.isLoggedIn) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.all(24.0),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(Icons.lock_outline_rounded,
                  size: 64, color: isDark ? Colors.white24 : Colors.black26),
              const SizedBox(height: 16),
              Text(
                'లాగిన్ అవసరం',
                style: TextStyle(
                  fontSize: 20,
                  fontWeight: FontWeight.bold,
                  color: isDark ? Colors.white : Colors.black87,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                'మీ పుష్ నోటిఫికేషన్ ప్రాధాన్యతలను మార్చుకోవడానికి దయచేసి సైన్ ఇన్ చేయండి.',
                textAlign: TextAlign.center,
                style: TextStyle(
                  fontSize: 14,
                  color: isDark ? Colors.white54 : Colors.black54,
                ),
              ),
              const SizedBox(height: 24),
              ElevatedButton(
                onPressed: () async {
                  await Navigator.push(
                    context,
                    MaterialPageRoute(
                        builder: (_) => const AccountLoginScreen()),
                  );
                  if (mounted) _loadPreferences();
                },
                style: ElevatedButton.styleFrom(
                  backgroundColor: AppColors.primary,
                  foregroundColor: Colors.white,
                  padding:
                      const EdgeInsets.symmetric(horizontal: 32, vertical: 14),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(12)),
                ),
                child: const Text('సైన్ ఇన్',
                    style: TextStyle(fontWeight: FontWeight.bold)),
              ),
            ],
          ),
        ),
      );
    }

    if (_isLoading) {
      return const Center(
          child: CircularProgressIndicator(color: AppColors.primary));
    }

    return SingleChildScrollView(
      padding: const EdgeInsets.all(16.0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Master switch card
          _buildCard(
            isDark,
            child: SwitchListTile(
              contentPadding:
                  const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
              title: Text(
                'అన్ని నోటిఫికేషన్‌లను ప్రారంభించండి',
                style: TextStyle(
                  fontWeight: FontWeight.bold,
                  fontSize: 16,
                  color: isDark ? Colors.white : Colors.black87,
                ),
              ),
              subtitle: Text(
                'బ్రేకింగ్ న్యూస్, కథనాలు మరియు హెచ్చరికల ప్రధాన స్విచ్',
                style: TextStyle(
                    fontSize: 12,
                    color: isDark ? Colors.white54 : Colors.black54),
              ),
              value: _enabled,
              activeTrackColor: AppColors.primary,
              onChanged: (val) => _savePreference('enabled', val),
            ),
          ),
          const SizedBox(height: 20),

          // Alerts & Updates
          _buildSectionHeader('హెచ్చరికలు & ప్రసారాలు', isDark),
          _buildCard(
            isDark,
            child: Column(
              children: [
                _buildSwitchTile(
                  'బ్రేకింగ్ న్యూస్',
                  'ముఖ్యమైన అత్యవసర మరియు ప్రధాన వార్తల నోటిఫికేషన్‌లు',
                  _value<bool>('breaking_news'),
                  _enabled,
                  (val) => _savePreference('breaking_news', val),
                  isDark,
                ),
                const Divider(height: 1),
                _buildSwitchTile(
                  'లైవ్ న్యూస్ ప్రసారాలు',
                  'ప్రత్యక్ష కవరేజ్ లేదా ముఖ్య సంఘటనలు ప్రారంభమైనప్పుడు హెచ్చరికలు',
                  _value<bool>('live_news'),
                  _enabled,
                  (val) => _savePreference('live_news', val),
                  isDark,
                ),
                const Divider(height: 1),
                _buildSwitchTile(
                  'స్థానిక వార్తలు & ప్రాంతీయ హెచ్చరికలు',
                  'మీ జిల్లా, మండలం మరియు గ్రామం నుంచి తాజా వార్తలు',
                  _value<bool>('local_news'),
                  _enabled,
                  (val) => _savePreference('local_news', val),
                  isDark,
                ),
              ],
            ),
          ),
          const SizedBox(height: 20),

          // Category Channels
          _buildSectionHeader('విభాగాల ప్రాధాన్యతలు', isDark),
          _buildCard(
            isDark,
            child: Column(
              children: [
                _buildSwitchTile(
                    'రాజకీయాలు',
                    'రాజకీయ వార్తలు, ప్రభుత్వ విధానాలు మరియు ఎన్నికల సమాచారం',
                    _value<bool>('politics'),
                    _enabled,
                    (val) => _savePreference('politics', val),
                    isDark),
                const Divider(height: 1),
                _buildSwitchTile(
                    'క్రీడలు',
                    'క్రికెట్ మ్యాచ్‌లు, స్కోర్లు మరియు టోర్నమెంట్ వార్తలు',
                    _value<bool>('sports'),
                    _enabled,
                    (val) => _savePreference('sports', val),
                    isDark),
                const Divider(height: 1),
                _buildSwitchTile(
                    'వినోదం',
                    'సినిమా వార్తలు, రివ్యూలు మరియు సెలబ్రిటీ అప్‌డేట్స్',
                    _value<bool>('entertainment'),
                    _enabled,
                    (val) => _savePreference('entertainment', val),
                    isDark),
                const Divider(height: 1),
                _buildSwitchTile(
                    'వ్యాపారం & ఫైనాన్స్',
                    'స్టాక్ మార్కెట్, ఆర్థిక వ్యవస్థ మరియు వ్యాపార వార్తలు',
                    _value<bool>('business'),
                    _enabled,
                    (val) => _savePreference('business', val),
                    isDark),
              ],
            ),
          ),
          const SizedBox(height: 20),

          _buildCard(
            isDark,
            child: ListTile(
              title: const Text('వార్తల భాష'),
              trailing: DropdownButton<String>(
                value: _value<String>('content_language'),
                items: const [
                  DropdownMenuItem(value: 'te', child: Text('తెలుగు')),
                  DropdownMenuItem(value: 'en', child: Text('English')),
                ],
                onChanged: (value) {
                  if (value != null) _savePreference('content_language', value);
                },
              ),
            ),
          ),
          const SizedBox(height: 20),

          // Quiet Hours and Frequency
          _buildSectionHeader('సమయాలు & పరిమితులు', isDark),
          _buildCard(
            isDark,
            child: Column(
              children: [
                ListTile(
                  contentPadding:
                      const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                  leading: const Icon(Icons.bedtime_outlined,
                      color: AppColors.primary),
                  title: Text(
                    'సైలెంట్ గంటలు',
                    style: TextStyle(
                        fontWeight: FontWeight.w600,
                        color: isDark ? Colors.white : Colors.black87),
                  ),
                  subtitle: Text(
                    '$_quietHoursStart నుండి $_quietHoursEnd మధ్య అత్యవసరం కాని నోటిఫికేషన్‌లను నిలిపివేయండి',
                    style: TextStyle(
                        fontSize: 12,
                        color: isDark ? Colors.white54 : Colors.black54),
                  ),
                ),
                const Divider(height: 1),
                ListTile(
                  contentPadding:
                      const EdgeInsets.symmetric(horizontal: 16, vertical: 4),
                  leading:
                      const Icon(Icons.speed_rounded, color: AppColors.primary),
                  title: Text(
                    'నోటిఫికేషన్ పరిమితులు',
                    style: TextStyle(
                        fontWeight: FontWeight.w600,
                        color: isDark ? Colors.white : Colors.black87),
                  ),
                  subtitle: _maxPerHour == null || _maxPerDay == null
                      ? null
                      : Text(
                          'గంటకు గరిష్టంగా $_maxPerHour (రోజుకు గరిష్టంగా $_maxPerDay)',
                          style: TextStyle(
                              fontSize: 12,
                              color: isDark ? Colors.white54 : Colors.black54),
                        ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 32),
        ],
      ),
    );
  }

  Widget _buildSectionHeader(String title, bool isDark) {
    return Padding(
      padding: const EdgeInsets.only(left: 4, bottom: 8),
      child: Text(
        title,
        style: TextStyle(
          fontSize: 12,
          fontWeight: FontWeight.bold,
          letterSpacing: 0.8,
          color: isDark ? Colors.white38 : Colors.black38,
        ),
      ),
    );
  }

  Widget _buildCard(bool isDark, {required Widget child}) {
    return Container(
      decoration: BoxDecoration(
        color: isDark ? const Color(0xFF1E1E1E) : Colors.white,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: isDark
              ? Colors.white.withValues(alpha: 0.05)
              : Colors.black.withValues(alpha: 0.05),
        ),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: 0.03),
            blurRadius: 8,
            offset: const Offset(0, 2),
          )
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(16),
        child: Material(type: MaterialType.transparency, child: child),
      ),
    );
  }

  Widget _buildSwitchTile(
    String title,
    String subtitle,
    bool value,
    bool parentEnabled,
    ValueChanged<bool> onChanged,
    bool isDark,
  ) {
    return SwitchListTile(
      contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 2),
      title: Text(
        title,
        style: TextStyle(
          fontWeight: FontWeight.w600,
          fontSize: 15,
          color: parentEnabled
              ? (isDark ? Colors.white : Colors.black87)
              : Colors.grey,
        ),
      ),
      subtitle: Text(
        subtitle,
        style: TextStyle(
          fontSize: 12,
          color: parentEnabled
              ? (isDark ? Colors.white54 : Colors.black54)
              : Colors.grey.shade600,
        ),
      ),
      value: value && parentEnabled,
      activeTrackColor: AppColors.primary,
      onChanged: parentEnabled ? onChanged : null,
    );
  }
}
