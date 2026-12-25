import 'dart:async';
import 'dart:io' show HttpDate;
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/poll.dart';
import '../core/navigation/poll_route_observer.dart';
import '../services/api_service.dart';
import '../services/poll_exposure.dart';
import '../services/sharing/share_content_builder.dart';
import '../state/app_state.dart';
import '../theme/app_theme.dart';

import 'sharing/share_sheet.dart';

/// A community poll: question, options, live results after voting.
///
/// Before the vote every option is a tappable row with an empty radio; one
/// tap selects a choice for the explicit Vote button. After the vote the rows turn into result bars, the reader's
/// pick is ticked and each share is shown as a percentage.
class PollCard extends StatefulWidget {
  final Poll poll;
  final ValueChanged<int>? onVoted;
  final ValueChanged<Poll>? onChanged;
  final VoidCallback? onUnavailable;

  /// Counts this card toward the reader's view limit for the poll
  /// ([PollExposure]). Off for the poll's own screen, opened on purpose.
  final bool trackExposure;

  /// Prefetched Spotlight cards only count once the reader lands on them.
  final bool active;

  const PollCard({
    super.key,
    required this.poll,
    this.onVoted,
    this.onChanged,
    this.onUnavailable,
    this.trackExposure = true,
    this.active = true,
  });

  @override
  State<PollCard> createState() => _PollCardState();
}

class _PollCardState extends State<PollCard>
    with WidgetsBindingObserver, RouteAware {
  int? _pendingIndex;
  ModalRoute<dynamic>? _route;

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!widget.trackExposure) {
      final route = ModalRoute.of(context);
      if (_route != route) {
        pollRouteObserver.unsubscribe(this);
        _route = route;
        if (route != null) pollRouteObserver.subscribe(this, route);
      }
    }
  }

  @override
  void didPopNext() {
    unawaited(_refresh());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!widget.trackExposure &&
        state == AppLifecycleState.resumed &&
        (ModalRoute.of(context)?.isCurrent ?? true)) {
      unawaited(_refresh());
    }
  }

  bool _isVoting = false;
  bool _justVoted = false;
  Poll? _freshPoll;
  String? _error;
  bool _unavailable = false;
  bool _mustRefresh = false;
  DateTime? _retryAt;
  late String _context;
  Timer? _expiryTimer;
  DateTime? _scheduledEnd;
  void _scheduleExpiry() {
    final end = _poll.endsAt;
    if (end == _scheduledEnd) return;
    _scheduledEnd = end;
    _expiryTimer?.cancel();
    if (end == null || _poll.closed) return;
    void refreshIfVisible() {
      if (mounted && (ModalRoute.of(context)?.isCurrent ?? true)) {
        unawaited(_refresh());
      }
    }

    final delay = end.difference(DateTime.now());
    if (delay.isNegative || delay == Duration.zero) {
      WidgetsBinding.instance.addPostFrameCallback((_) => refreshIfVisible());
    } else {
      _expiryTimer = Timer(delay, refreshIfVisible);
    }
  }

  Poll get _poll => _freshPoll ?? widget.poll;

  @override
  void didUpdateWidget(covariant PollCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.trackExposure &&
        widget.active &&
        (!oldWidget.active || oldWidget.poll.id != widget.poll.id)) {
      PollExposure.instance.markShown(widget.poll.id);
    }
    if (!identical(oldWidget.poll, widget.poll)) {
      _freshPoll = null;
      _pendingIndex = null;
      _error = null;
      _mustRefresh = false;
      _unavailable = false;
      _justVoted = false;
      _context = ApiService.pollContextKey;
    }
  }

  void _onReaderChanged() {
    if (_context != ApiService.pollContextKey && mounted) {
      setState(() {
        _unavailable = true;
        _freshPoll = null;
      });
    }
  }

  @override
  void dispose() {
    _expiryTimer?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    pollRouteObserver.unsubscribe(this);
    AppState.instance.removeListener(_onReaderChanged);
    super.dispose();
  }

  Future<void> _refresh() async {
    if (_isVoting ||
        _context != ApiService.pollContextKey ||
        (_retryAt?.isAfter(DateTime.now()) ?? false)) {
      return;
    }
    setState(() => _isVoting = true);
    try {
      final fresh = await ApiService.instance.fetchPollDetail(widget.poll.id);
      if (!mounted || _context != ApiService.pollContextKey) return;
      setState(() {
        _freshPoll = fresh;
        _pendingIndex = null;
        _error = null;
        _mustRefresh = false;
        _unavailable = false;
        _justVoted = false;
      });
      widget.onChanged?.call(fresh);
    } catch (e) {
      if (mounted) _handleError(e);
    } finally {
      if (mounted) setState(() => _isVoting = false);
    }
  }

  String _message(dynamic value) {
    if (value is Map) {
      return value.values.map(_message).where((s) => s.isNotEmpty).join('\n');
    }
    if (value is List) {
      return value.map(_message).where((s) => s.isNotEmpty).join('\n');
    }
    return value?.toString() ?? '';
  }

  void _handleError(Object e) {
    String message =
        'Could not confirm your vote. Refresh results before retrying.';
    if (e is DioException) {
      final status = e.response?.statusCode;
      final body = e.response?.data;
      final errors = body is Map ? body['errors'] : null;
      if (errors is Map) {
        final details = _message(errors['details']);
        final fallback = _message(errors['message']);
        if (details.isNotEmpty || fallback.isNotEmpty) {
          message = details.isNotEmpty ? details : fallback;
        }
      }
      if (status == 403 || status == 404) {
        _unavailable = true;
        widget.onUnavailable?.call();
      }
      if (status == 429) {
        final raw = e.response?.headers.value('retry-after');
        final seconds = int.tryParse(raw ?? '');
        DateTime? retryDate;
        try {
          if (raw != null) retryDate = HttpDate.parse(raw);
        } catch (_) {}
        _retryAt = seconds != null
            ? DateTime.now().add(Duration(seconds: seconds))
            : retryDate ?? DateTime.now().add(const Duration(seconds: 60));
      }
    }
    setState(() {
      _error = message;
      _mustRefresh = true;
    });
  }

  bool get _telugu => AppState.instance.language == 'Telugu';

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _context = ApiService.pollContextKey;
    AppState.instance.addListener(_onReaderChanged);
    if (widget.trackExposure && widget.active) {
      PollExposure.instance.markShown(widget.poll.id);
    }
  }

  Future<void> _vote(int index) async {
    final poll = _poll;
    if (poll.hasVoted ||
        poll.closed ||
        _isVoting ||
        _mustRefresh ||
        _unavailable ||
        _context != ApiService.pollContextKey) {
      return;
    }
    HapticFeedback.selectionClick();
    setState(() {
      _isVoting = true;
      _error = null;
    });
    try {
      final fresh = await ApiService.instance.votePoll(poll.id,
          optionId: index < poll.optionItems.length
              ? poll.optionItems[index].id
              : null,
          optionIndex: index);
      if (!mounted || _context != ApiService.pollContextKey) return;
      setState(() {
        _freshPoll = fresh;
        _justVoted = fresh.hasVoted;
        _pendingIndex = null;
      });
      widget.onChanged?.call(fresh);
      HapticFeedback.mediumImpact();
      widget.onVoted?.call(index);
    } catch (e) {
      if (!mounted || _context != ApiService.pollContextKey) return;
      _handleError(e);
      // A timed-out POST may already be committed. Reconcile before allowing
      // any deliberate retry, including duplicate/expired/stale-option errors.
      final status = e is DioException ? e.response?.statusCode : null;
      if (status == null || status == 400 || status >= 500) {
        try {
          final fresh = await ApiService.instance.fetchPollDetail(poll.id);
          if (!mounted || _context != ApiService.pollContextKey) return;
          setState(() {
            _freshPoll = fresh;
            _mustRefresh = false;
            // Never keep a ballot index after stale options were rejected.
            // For uncertain network outcomes, preserve only the same option ID.
            final selectedId = index < poll.optionItems.length
                ? poll.optionItems[index].id
                : null;
            final refreshedIndex = selectedId == null
                ? (index < fresh.options.length ? index : -1)
                : fresh.optionItems.indexWhere((o) => o.id == selectedId);
            _pendingIndex =
                status != 400 && refreshedIndex >= 0 ? refreshedIndex : null;
            if (fresh.hasVoted) {
              _error = null;
              _pendingIndex = null;
            }
          });
          widget.onChanged?.call(fresh);
        } catch (refreshError) {
          if (mounted) _handleError(refreshError);
        }
      }
    } finally {
      if (mounted) setState(() => _isVoting = false);
    }
  }

  String _votesLabel(int n) => _telugu
      ? '$n ${n == 1 ? 'ఓటు' : 'ఓట్లు'}'
      : '$n ${n == 1 ? 'vote' : 'votes'}';

  /// "2 రోజులు మిగిలి ఉన్నాయి" / "Ends in 3 h"; null when there is no end.
  String? _timeLeft(Poll poll) {
    if (poll.closed) return _telugu ? 'పోల్ ముగిసింది' : 'Poll closed';
    final end = poll.endsAt;
    if (end == null) return null;
    final left = end.difference(DateTime.now());
    if (left.isNegative) {
      return _telugu ? 'స్థితిని తనిఖీ చేయండి' : 'Refresh for latest status';
    }
    if (left.inDays >= 1) {
      return _telugu
          ? '${left.inDays} రోజులు మిగిలి ఉన్నాయి'
          : '${left.inDays} days left';
    }
    final h = left.inHours.clamp(1, 23);
    return _telugu ? '$h గంటలు మిగిలి ఉన్నాయి' : '$h h left';
  }

  @override
  Widget build(BuildContext context) {
    if (_unavailable) {
      return Card(
          child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(mainAxisSize: MainAxisSize.min, children: [
                const Text(
                    'This poll is unavailable. Return to the feed and refresh.'),
                if (_error != null)
                  Semantics(liveRegion: true, child: Text(_error!)),
                if (_context == ApiService.pollContextKey)
                  TextButton(
                      onPressed: _isVoting ? null : _refresh,
                      child: const Text('Refresh poll')),
              ])));
    }
    _scheduleExpiry();
    final poll = _poll;
    final hasVoted = poll.hasVoted;
    final closed = poll.closed;
    final showResults = hasVoted || closed;
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final cardBg = isDark ? AppColors.cardDarkNavy : Colors.white;
    final muted = isDark ? const Color(0xffc4c9d6) : const Color(0xff535c70);
    final timeLeft = _timeLeft(poll);
    final coverage = _telugu
        ? const {
              'global': 'అన్ని ప్రాంతాలు',
              'state': 'రాష్ట్రం',
              'district': 'జిల్లా',
              'mandal': 'మండలం',
              'village': 'గ్రామం',
              'municipality': 'మున్సిపాలిటీ / పట్టణం',
              'assembly': 'అసెంబ్లీ నియోజకవర్గం',
            }[poll.coverageLevel] ??
            'ప్రాంతీయ'
        : poll.coverageLabel;
    final success = isDark ? const Color(0xff69dfb3) : const Color(0xff087353);
    return Container(
        key: const Key('poll_card'),
        decoration: BoxDecoration(
          color: cardBg,
          borderRadius: BorderRadius.circular(24),
          border: Border.all(
              color: isDark ? AppColors.borderDark : const Color(0xffe7e8ee)),
          boxShadow: const [
            BoxShadow(
                color: Color(0x150f1832), blurRadius: 24, offset: Offset(0, 8))
          ],
        ),
        clipBehavior: Clip.antiAlias,
        child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Container(
                  decoration: const BoxDecoration(
                      gradient: LinearGradient(
                          begin: Alignment.topLeft,
                          end: Alignment.bottomRight,
                          colors: [
                        Color(0xff211c3c),
                        Color(0xff611b40),
                        Color(0xffa51036)
                      ])),
                  padding: const EdgeInsets.fromLTRB(16, 6, 8, 18),
                  child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(children: [
                          const Icon(Icons.poll_rounded,
                              color: Color(0xffffcb9f), size: 23),
                          const SizedBox(width: 8),
                          Expanded(
                              child: Text(
                                  _telugu ? 'ప్రజాభిప్రాయం' : 'Community Poll',
                                  style: const TextStyle(
                                      fontSize: 14,
                                      fontWeight: FontWeight.w700,
                                      color: Color(0xffffe0c5)))),
                          IconButton(
                              tooltip: _telugu
                                  ? 'పోల్‌ను రిఫ్రెష్ చేయండి'
                                  : 'Refresh poll',
                              onPressed: _isVoting ? null : _refresh,
                              icon: const Icon(Icons.refresh_rounded,
                                  size: 21, color: Colors.white)),
                          IconButton(
                              key: const Key('poll_share'),
                              tooltip:
                                  _telugu ? 'పోల్ షేర్ చేయండి' : 'Share poll',
                              icon: const Icon(Icons.share_rounded,
                                  size: 20, color: Colors.white),
                              onPressed: () => ShareSheet.show(
                                  context,
                                  ShareContentBuilder.fromPoll(
                                      id: poll.id, question: poll.question))),
                        ]),
                        Padding(
                            padding: const EdgeInsets.fromLTRB(0, 6, 8, 14),
                            child: Semantics(
                                header: true,
                                child: Text(poll.question,
                                    key: const Key('poll_question'),
                                    style: const TextStyle(
                                        fontSize: 20,
                                        height: 1.48,
                                        fontWeight: FontWeight.w800,
                                        color: Colors.white)))),
                        DefaultTextStyle(
                            style: DefaultTextStyle.of(context).style.copyWith(
                                fontSize: 12.5,
                                color: Colors.white,
                                fontWeight: FontWeight.w500),
                            child: Wrap(spacing: 16, runSpacing: 6, children: [
                              _PollMeta(
                                  icon: poll.coverageLevel == 'global'
                                      ? Icons.public_rounded
                                      : Icons.place_outlined,
                                  child: Text(coverage,
                                      key: const Key('poll_coverage'))),
                              if (timeLeft != null)
                                _PollMeta(
                                    icon: Icons.schedule_rounded,
                                    child: Text(timeLeft,
                                        key: const Key('poll_time_left'))),
                            ])),
                      ])),
              Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (_error != null)
                          Semantics(
                              liveRegion: true,
                              child: Padding(
                                  padding: const EdgeInsets.only(bottom: 10),
                                  child: Text(_error!,
                                      key: const Key('poll_error'),
                                      style: TextStyle(
                                          color: Theme.of(context)
                                              .colorScheme
                                              .error)))),
                        Text(
                          showResults
                              ? (closed
                                  ? (_telugu ? 'తుది ఫలితాలు' : 'Final results')
                                  : (_telugu
                                      ? 'ప్రస్తుత ఫలితాలు'
                                      : 'Current results'))
                              : (_telugu
                                  ? 'ఒక ఎంపికను ఎంచుకుని ఓటు వేయండి'
                                  : 'Select an option, then tap Vote'),
                          style: TextStyle(
                              fontSize: 13,
                              fontWeight: FontWeight.w600,
                              color: muted),
                        ),
                        const SizedBox(height: 14),
                        for (var i = 0; i < poll.options.length; i++)
                          Padding(
                            padding: const EdgeInsets.only(bottom: 10),
                            child: _OptionRow(
                              key: Key('poll_option_$i'),
                              label: poll.options[i],
                              percent: poll.percentFor(i).clamp(0.0, 1.0),
                              showResults: showResults,
                              selected: (showResults
                                      ? poll.selectedOption
                                      : _pendingIndex) ==
                                  i,
                              index: i,
                              voteLabel: _votesLabel(
                                  i < poll.votes.length ? poll.votes[i] : 0),
                              enabled: !showResults &&
                                  !_isVoting &&
                                  !_mustRefresh &&
                                  !_unavailable,
                              onTap: () {
                                HapticFeedback.selectionClick();
                                setState(() => _pendingIndex = i);
                              },
                            ),
                          ),
                        if (!showResults)
                          Padding(
                            padding: const EdgeInsets.only(bottom: 12),
                            child: FilledButton(
                              key: const Key('poll_vote_submit'),
                              style: FilledButton.styleFrom(
                                  minimumSize: const Size(0, 50),
                                  shape: RoundedRectangleBorder(
                                      borderRadius: BorderRadius.circular(15)),
                                  backgroundColor: const Color(0xffc11036),
                                  foregroundColor: Colors.white,
                                  disabledBackgroundColor: isDark
                                      ? AppColors.surfaceElevatedDark
                                      : const Color(0xffeef0f5),
                                  disabledForegroundColor: muted,
                                  textStyle: Theme.of(context)
                                      .textTheme
                                      .titleMedium
                                      ?.copyWith(fontWeight: FontWeight.w700)),
                              onPressed: _pendingIndex == null ||
                                      _isVoting ||
                                      _mustRefresh
                                  ? null
                                  : () => _vote(_pendingIndex!),
                              child: Text(_telugu ? 'ఓటు వేయండి' : 'Vote'),
                            ),
                          ),
                        Wrap(
                            alignment: WrapAlignment.spaceBetween,
                            crossAxisAlignment: WrapCrossAlignment.center,
                            spacing: 10,
                            runSpacing: 8,
                            children: [
                              _PollMeta(
                                  icon: Icons.groups_rounded,
                                  color: muted,
                                  child: Text(_votesLabel(poll.totalVotes),
                                      key: const Key('poll_total'),
                                      style: TextStyle(
                                          color: muted,
                                          fontWeight: FontWeight.w600,
                                          fontSize: 13))),
                              if (_isVoting)
                                const SizedBox.square(
                                    dimension: 18,
                                    child: CircularProgressIndicator(
                                        strokeWidth: 2))
                              else if (hasVoted)
                                Semantics(
                                    liveRegion: true,
                                    key: const Key('poll_voted_note'),
                                    child: _PollMeta(
                                        icon: Icons.verified_rounded,
                                        color: success,
                                        child: Text(
                                            _justVoted
                                                ? (_telugu
                                                    ? 'ధన్యవాదాలు! ఓటు నమోదైంది'
                                                    : 'Thanks! Vote counted')
                                                : (_telugu
                                                    ? 'మీరు ఓటు వేశారు'
                                                    : 'You voted'),
                                            style: TextStyle(
                                                color: success,
                                                fontSize: 13,
                                                fontWeight: FontWeight.w700)))),
                            ])
                      ]))
            ]));
  }
}

class _PollMeta extends StatelessWidget {
  const _PollMeta(
      {required this.icon, required this.child, this.color = Colors.white});
  final IconData icon;
  final Widget child;
  final Color color;
  @override
  Widget build(BuildContext context) =>
      Row(mainAxisSize: MainAxisSize.min, children: [
        Icon(icon, size: 17, color: color),
        const SizedBox(width: 6),
        Flexible(child: child)
      ]);
}

class _OptionRow extends StatelessWidget {
  const _OptionRow({
    super.key,
    required this.label,
    required this.percent,
    required this.voteLabel,
    required this.showResults,
    required this.selected,
    required this.index,
    required this.enabled,
    required this.onTap,
  });

  final String label;
  final double percent;
  final String voteLabel;
  final bool showResults;
  final bool selected;
  final int index;
  final bool enabled;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final ink = isDark ? AppColors.textLight : AppColors.textDark;

    final accent = isDark ? const Color(0xffff91a6) : const Color(0xffbb1034);
    final muted = isDark ? const Color(0xffc4c9d6) : const Color(0xff535c70);
    final neutral =
        isDark ? AppColors.surfaceElevatedDark : const Color(0xfff2f4f9);
    final pct = '${(percent * 100).toStringAsFixed(1)}%';
    final duration = MediaQuery.disableAnimationsOf(context)
        ? Duration.zero
        : const Duration(milliseconds: 220);
    return Semantics(
        excludeSemantics: true,
        button: enabled,
        checked: selected,
        inMutuallyExclusiveGroup: true,
        onTap: enabled ? onTap : null,
        label: showResults ? '$label, $voteLabel, $pct' : label,
        child: AnimatedContainer(
            duration: duration,
            constraints: const BoxConstraints(minHeight: 56),
            decoration: BoxDecoration(
                color: selected
                    ? accent.withValues(alpha: isDark ? 0.13 : 0.055)
                    : Colors.transparent,
                border: Border.all(
                    color: selected
                        ? accent
                        : isDark
                            ? AppColors.borderDark
                            : const Color(0xffd9dee8),
                    width: 1.4),
                borderRadius: BorderRadius.circular(16)),
            child: Material(
                color: Colors.transparent,
                child: InkWell(
                    borderRadius: BorderRadius.circular(15),
                    onTap: enabled ? onTap : null,
                    child: Padding(
                        padding: const EdgeInsets.symmetric(
                            horizontal: 12, vertical: 11),
                        child: Column(
                            mainAxisSize: MainAxisSize.min,
                            crossAxisAlignment: CrossAxisAlignment.stretch,
                            children: [
                              Row(children: [
                                if (showResults && selected)
                                  Icon(Icons.check_circle_rounded,
                                      size: 28, color: accent)
                                else
                                  Container(
                                      width: 30,
                                      height: 30,
                                      alignment: Alignment.center,
                                      decoration: BoxDecoration(
                                          color: selected ? accent : neutral,
                                          borderRadius:
                                              BorderRadius.circular(10)),
                                      child: Text(
                                          String.fromCharCode(65 + index),
                                          textScaler: TextScaler.noScaling,
                                          style: TextStyle(
                                              fontSize: 14,
                                              fontWeight: FontWeight.w800,
                                              color: selected
                                                  ? (isDark
                                                      ? Colors.black
                                                      : Colors.white)
                                                  : muted))),
                                const SizedBox(width: 10),
                                Expanded(
                                    child: Text(label,
                                        style: TextStyle(
                                            fontSize: 16,
                                            height: 1.45,
                                            fontWeight: FontWeight.w600,
                                            color: selected ? accent : ink))),
                                if (!showResults) ...[
                                  const SizedBox(width: 8),
                                  Icon(
                                      selected
                                          ? Icons.radio_button_checked_rounded
                                          : Icons
                                              .radio_button_unchecked_rounded,
                                      size: 23,
                                      color: selected ? accent : muted)
                                ]
                              ]),
                              if (showResults) ...[
                                const SizedBox(height: 10),
                                TweenAnimationBuilder<double>(
                                    tween: Tween(begin: 0, end: percent),
                                    duration: duration,
                                    curve: Curves.easeOutCubic,
                                    builder: (_, v, child) =>
                                        LinearProgressIndicator(
                                            value: v,
                                            minHeight: 7,
                                            borderRadius:
                                                BorderRadius.circular(6),
                                            color: selected
                                                ? accent
                                                : const Color(0xff7987be),
                                            backgroundColor: neutral)),
                                const SizedBox(height: 6),
                                Wrap(
                                    alignment: WrapAlignment.spaceBetween,
                                    spacing: 8,
                                    children: [
                                      Text(voteLabel,
                                          key: ValueKey('poll_count_$label'),
                                          style: TextStyle(
                                              fontSize: 13, color: muted)),
                                      Text(pct,
                                          style: TextStyle(
                                              fontSize: 14,
                                              fontWeight: FontWeight.w800,
                                              color: selected ? accent : ink,
                                              fontFeatures: const [
                                                FontFeature.tabularFigures()
                                              ])),
                                    ])
                              ]
                            ]))))));
  }
}
