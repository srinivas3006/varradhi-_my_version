import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import '../../models/news_article.dart';
import '../../screens/news_detail_screen.dart';
import '../../state/app_state.dart';
import '../../utils/share_service.dart';
import 'growth_api.dart';

String _t(String te, String en) =>
    AppState.instance.language == 'Telugu' ? te : en;
String _date(dynamic raw, {bool month = false}) {
  final d = DateTime.tryParse('$raw');
  if (d == null) return '';
  return DateFormat(month ? 'MMM yyyy' : 'd MMM yyyy')
      .format(d.toUtc().add(const Duration(hours: 5, minutes: 30)));
}

String _error(Object? e) {
  if (e is GrowthError) {
    if (e.status == 429) {
      return _t('కొద్దిసేపటి తర్వాత మళ్లీ ప్రయత్నించండి', 'Please retry later');
    }
    if (e.hidden) {
      return _t('ప్రస్తుతం బోనస్ అందుబాటులో లేదు',
          'Share & Earn is currently unavailable');
    }
    if (e.code == 'STORY_UNAVAILABLE') {
      return _t(
          'ఈ వార్తకు బోనస్ వర్తించదు', 'This story is no longer eligible');
    }
    if (e.status == 401) {
      return _t('మళ్లీ లాగిన్ అవ్వండి', 'Please sign in again');
    }
  }
  return _t(
      'లోడ్ కాలేదు. మళ్లీ ప్రయత్నించండి', 'Unable to load. Please retry.');
}

class StoryActions extends StatefulWidget {
  const StoryActions(
      {super.key,
      required this.id,
      required this.title,
      this.earn = true,
      this.again = false});
  final String id, title;
  final bool earn, again;
  @override
  State<StoryActions> createState() => _StoryActionsState();
}

class _StoryActionsState extends State<StoryActions> {
  bool busy = false, hidden = false;
  Future<void> share(bool tracked) async {
    if (busy) return;
    setState(() => busy = true);
    final id = widget.id;
    final api = GrowthApi();
    try {
      final url =
          tracked ? await api.share(id) : 'https://vaaradhinews.com/ugc/$id/';
      if (!mounted || id != widget.id || (tracked && !api.current)) return;
      await ShareService.shareText('${widget.title}\n$url',
          subject: widget.title);
    } catch (e) {
      if (mounted) {
        if (e is GrowthError && (e.hidden || e.code == 'STORY_UNAVAILABLE')) {
          hidden = true;
        }
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(_error(e))));
      }
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!validId(widget.id)) return const SizedBox.shrink();
    return Wrap(crossAxisAlignment: WrapCrossAlignment.center, children: [
      IconButton(
          tooltip: _t('బోనస్ లేకుండా షేర్ చేయండి', 'Share without rewards'),
          icon: const Icon(Icons.share_outlined, size: 19),
          onPressed: busy ? null : () => share(false)),
      if (widget.earn && !hidden)
        TextButton.icon(
          onPressed: busy ? null : () => share(true),
          icon: busy
              ? const SizedBox.square(
                  dimension: 16,
                  child: CircularProgressIndicator(strokeWidth: 2))
              : const Icon(Icons.toll_outlined, size: 18),
          label: Text(widget.again
              ? _t('మళ్లీ షేర్ చేయండి', 'Share again')
              : 'Share & Earn'),
        )
    ]);
  }
}

class GrowthEntry extends StatefulWidget {
  const GrowthEntry({super.key, this.progress = false, this.id, this.title});
  final bool progress;
  final String? id, title;
  @override
  State<GrowthEntry> createState() => _GrowthEntryState();
}

class _GrowthEntryState extends State<GrowthEntry> {
  late final api = GrowthApi();
  late Future<Json> request = load();
  Future<Json> load() async {
    if (widget.progress) return api.progress();
    return api.rules();
  }

  @override
  Widget build(BuildContext context) => FutureBuilder<Json>(
      future: request,
      builder: (context, s) {
        final d = s.data;
        final active = api.current &&
            d != null &&
            (widget.progress || d['enabled'] == true);
        if (widget.id != null) {
          return StoryActions(
              id: widget.id!, title: widget.title ?? '', earn: active);
        }
        if (!active) return const SizedBox.shrink();
        final q = number(d['qualified_readers']),
            credit = number(d['credited_bonus_coins']);
        return Card(
            clipBehavior: Clip.antiAlias,
            child: ListTile(
                leading:
                    const Icon(Icons.trending_up_rounded, color: Colors.green),
                title: const Text('Share & Earn',
                    style: TextStyle(fontWeight: FontWeight.bold)),
                subtitle: Text(widget.progress
                    ? _t('$q అర్హులైన పాఠకులు • $credit కాయిన్లు జమ',
                        '$q qualified readers • $credit coins credited')
                    : _t('బోనస్ వివరాలు, మీ పురోగతి',
                        'Milestones and shared news')),
                trailing: const Icon(Icons.chevron_right),
                onTap: () async {
                  await Navigator.of(context).push(
                      MaterialPageRoute(builder: (_) => const GrowthScreen()));
                  if (mounted && api.current) setState(() => request = load());
                }));
      });
}

List<Json> tiers(Json campaign) {
  final values = campaign['tiers'];
  return values is List
      ? (values.whereType<Json>().toList()
        ..sort((a, b) => number(a['readers']).compareTo(number(b['readers']))))
      : [];
}

class GrowthScreen extends StatefulWidget {
  const GrowthScreen({super.key, this.client});
  final GrowthApi? client;
  @override
  State<GrowthScreen> createState() => _GrowthScreenState();
}

class _GrowthScreenState extends State<GrowthScreen> {
  late final api = widget.client ?? GrowthApi();
  late Future<Json> request = api.dashboard();
  Future<void> refresh() async {
    setState(() => request = api.dashboard());
    try {
      await request;
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) => Scaffold(
      appBar: AppBar(title: const Text('Share & Earn')),
      body: SafeArea(
          child: FutureBuilder<Json>(
              future: request,
              builder: (context, s) {
                if (s.connectionState != ConnectionState.done) {
                  return const Center(child: CircularProgressIndicator());
                }
                if (!api.current) return const SizedBox.shrink();
                final d = s.data;
                final c = d?['campaign'];
                if (d == null || c is! Json || c['enabled'] != true) {
                  return Center(
                      child: TextButton.icon(
                          icon: const Icon(Icons.refresh),
                          label: Text(_error(s.error)),
                          onPressed: refresh));
                }
                final count = number(d['qualified_readers']);
                final levels = tiers(c);
                final next = levels
                    .where((v) => number(v['readers']) > count)
                    .firstOrNull;
                final target = number(next?['readers']);
                final ink = Theme.of(context).colorScheme.primary;
                Widget section(String te, String en) => Padding(
                    padding: const EdgeInsets.only(top: 18, bottom: 8),
                    child: Text(_t(te, en),
                        style: Theme.of(context)
                            .textTheme
                            .titleMedium
                            ?.copyWith(fontWeight: FontWeight.bold)));
                Widget stat(String key, String te, String en) => Padding(
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    child: Row(children: [
                      Expanded(child: Text(_t(te, en))),
                      Text(
                          number(d[key]).toString() +
                              (key == 'bonus_percentage' ? '%' : ''),
                          style: const TextStyle(fontWeight: FontWeight.w700))
                    ]));
                return RefreshIndicator(
                    onRefresh: refresh,
                    child: ListView(
                        physics: const AlwaysScrollableScrollPhysics(),
                        padding: const EdgeInsets.all(18),
                        children: [
                          DecoratedBox(
                              decoration: BoxDecoration(
                                  color: ink.withValues(alpha: 0.08),
                                  borderRadius: BorderRadius.circular(18)),
                              child: Padding(
                                  padding: const EdgeInsets.all(18),
                                  child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        Text(_date(c['month'], month: true)),
                                        Text('$count',
                                            style: TextStyle(
                                                fontSize: 38,
                                                fontWeight: FontWeight.w900,
                                                color: ink)),
                                        Text(_t('అర్హులైన కొత్త పాఠకులు',
                                            'Qualified new readers')),
                                        const SizedBox(height: 14),
                                        if (target > 0) ...[
                                          LinearProgressIndicator(
                                              value: (count / target)
                                                  .clamp(0, 1)
                                                  .toDouble(),
                                              minHeight: 7,
                                              borderRadius:
                                                  BorderRadius.circular(6)),
                                          const SizedBox(height: 10),
                                          Text(_t(
                                              '${next?['percent']}% బోనస్ కోసం ఇంకా ${target - count} అర్హులైన పాఠకులు కావాలి',
                                              '${target - count} more qualified readers to reach ${next?['percent']}%'))
                                        ] else if (levels.isNotEmpty)
                                          Text(_t(
                                              'చివరి లక్ష్యాన్ని చేరుకున్నారు',
                                              'Highest milestone reached')),
                                      ]))),
                          section('బోనస్ కాయిన్లు', 'Bonus coins'),
                          stat('eligible_base_coins', 'అర్హత గల కాయిన్లు',
                              'Eligible base coins'),
                          stat('bonus_percentage', 'బోనస్ శాతం', 'Bonus rate'),
                          stat('earned_bonus_coins', 'సంపాదించినవి', 'Earned'),
                          stat('credited_bonus_coins', 'వాలెట్‌లో జమ',
                              'Credited to wallet'),
                          stat('pending_bonus_coins', 'పరిశీలనలో',
                              'Pending credit'),
                          section('షేర్ చేసిన వార్తలు', 'Reach'),
                          stat('stories', 'వార్తలు', 'Shared stories'),
                          stat('clicks', 'క్లిక్‌లు', 'Clicks'),
                          stat('installs', 'ఇన్‌స్టాల్‌లు', 'Install claims'),
                          stat('opened', 'వార్తను తెరిచినవారు', 'Story opens'),
                          stat('in_review', 'సమీక్షలో', 'In review'),
                          const Divider(),
                          for (final history in [false, true])
                            ListTile(
                                contentPadding: EdgeInsets.zero,
                                leading: Icon(history
                                    ? Icons.history
                                    : Icons.newspaper_outlined),
                                trailing: const Icon(Icons.chevron_right),
                                title: Text(_listTitle(history)),
                                onTap: () => Navigator.push(
                                    context,
                                    MaterialPageRoute(
                                        builder: (_) => _GrowthList(history)))),
                          section('బోనస్ లక్ష్యాలు', 'Bonus milestones'),
                          for (final level in levels)
                            ListTile(
                                contentPadding: EdgeInsets.zero,
                                leading: Icon(
                                    count >= number(level['readers'])
                                        ? Icons.check_circle
                                        : Icons.circle_outlined,
                                    color: ink),
                                title: Text(
                                    '${level['readers']} ${_t('పాఠకులు', 'readers')}'),
                                trailing: Text('${level['percent']}%')),
                          section('ఎలా పని చేస్తుంది?', 'How it works'),
                          Text(_t(
                              'మీ ఆమోదించిన వార్తను Share & Earn ద్వారా షేర్ చేయండి. కొత్త పాఠకులు Play Store నుండి యాప్ ఇన్‌స్టాల్ చేసి, ఖాతా తెరిచి, మొబైల్ ధృవీకరించి, ${c['window_days']} రోజుల్లో ఆ వార్తను కనీసం ${c['minimum_seconds']} సెకన్లు చదవాలి. అర్హులైన పాఠకులే లెక్కలోకి వస్తారు.',
                              'Share approved news from My News. New readers must install through Play, sign up, verify their phone and read that story for at least ${c['minimum_seconds']} seconds within ${c['window_days']} days. Only qualified readers count.')),
                          const SizedBox(height: 10),
                          Text(_t(
                              'అత్యధిక అర్హత శాతం మాత్రమే వర్తిస్తుంది. పరిమితి ${c['reporter_cap']} కాయిన్లు. కనీస నిరీక్షణ ${c['delay_hours']} గంటలు. సమీక్ష, అందుబాటులో ఉన్న బడ్జెట్ ఆధారంగా జమ మారవచ్చు.',
                              'Only the highest tier applies. Reporter cap ${c['reporter_cap']} coins. Allow at least ${c['delay_hours']} hours for checks. Review and available funds can affect credits.')),
                          if (c['require_review'] == true)
                            Text(_t('నిర్వాహకుల సమీక్ష అవసరం',
                                'Admin review required')),
                        ]));
              })));
}

String _listTitle(bool history) => history
    ? _t('బోనస్ చరిత్ర', 'Bonus history')
    : _t('షేర్ చేసిన వార్తలు', 'My shared news');

class _GrowthList extends StatefulWidget {
  const _GrowthList(this.history);
  final bool history;
  @override
  State<_GrowthList> createState() => _GrowthListState();
}

class _GrowthListState extends State<_GrowthList> {
  late final api = GrowthApi();
  final rows = <Json>[];
  final seen = <String>{};
  String? next;
  bool busy = false;
  Object? error;
  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load({bool more = false}) async {
    if (busy) return;
    setState(() {
      busy = true;
      error = null;
      if (!more) {
        rows.clear();
        seen.clear();
        next = null;
      }
    });
    try {
      final result = await api.page(widget.history, next);
      if (!mounted || !api.current) return;
      if (next != null) seen.add(next!);
      rows.addAll(result.rows);
      next = seen.contains(result.next) ? null : result.next;
    } catch (e) {
      error = e;
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
      appBar: AppBar(title: Text(_listTitle(widget.history))),
      body: SafeArea(
          child: RefreshIndicator(
              onRefresh: load,
              child: ListView.builder(
                  physics: const AlwaysScrollableScrollPhysics(),
                  padding: const EdgeInsets.all(14),
                  itemCount: rows.length + 1,
                  itemBuilder: (context, i) {
                    if (!api.current) return const SizedBox.shrink();
                    if (i == rows.length) {
                      if (busy) {
                        return const Center(child: CircularProgressIndicator());
                      }
                      if (error != null || next != null) {
                        return TextButton(
                            onPressed: () => load(more: next != null),
                            child: Text(error == null
                                ? _t('మరిన్ని', 'Load more')
                                : _error(error)));
                      }
                      return Center(
                          child: Text(rows.isEmpty
                              ? _t('ఇంకా వివరాలు లేవు', 'No records yet')
                              : ''));
                    }
                    final r = rows[i];
                    if (widget.history) {
                      final m = r['metadata'] is Json
                          ? r['metadata'] as Json
                          : <String, dynamic>{};
                      return Card(
                          child: ListTile(
                              title: Text(
                                  '${r['coins']} ${_t('కాయిన్లు', 'coins')}  ·  ₹${r['value_rupees']}'),
                              subtitle: Text(
                                  '${_date(m['month'], month: true)}  ·  ${m['percent']}%  ·  ${m['qualified_readers']} ${_t('పాఠకులు', 'readers')}\n${_date(r['created_at'])}  ·  ${r['status']}')));
                    }
                    final title = r['submission__title']?.toString() ?? '';
                    final thumb =
                        r['submission__thumbnail_url']?.toString() ?? '';
                    final id = r['submission_id']?.toString() ?? '';
                    const icon = Icon(Icons.newspaper, size: 38);
                    return Card(
                        child: Padding(
                            padding: const EdgeInsets.all(12),
                            child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  ListTile(
                                      contentPadding: EdgeInsets.zero,
                                      leading: thumb.isEmpty
                                          ? icon
                                          : Image.network(thumb,
                                              width: 58,
                                              height: 58,
                                              fit: BoxFit.cover,
                                              errorBuilder: (_, __, ___) =>
                                                  icon),
                                      title: Text(title),
                                      subtitle: Text(_date(r['created_at'])),
                                      onTap: !validId(id)
                                          ? null
                                          : () => Navigator.push(
                                              context,
                                              MaterialPageRoute(
                                                  builder: (_) =>
                                                      NewsDetailScreen(
                                                          article: NewsArticle
                                                              .fromJson({
                                                        'id': id,
                                                        'feed_item_type': 'ugc'
                                                      }))))),
                                  Text(_t(
                                      'క్లిక్‌లు ${number(r['clicks'])} • ఇన్‌స్టాల్‌లు ${number(r['installs'])} • తెరిచినవారు ${number(r['opened'])} • అర్హులు ${number(r['qualified_readers'])}',
                                      '${number(r['clicks'])} clicks • ${number(r['installs'])} installs • ${number(r['opened'])} opens • ${number(r['qualified_readers'])} qualified')),
                                  StoryActions(
                                      key: ValueKey(id),
                                      id: id,
                                      title: title,
                                      again: true)
                                ])));
                  }))));
}
