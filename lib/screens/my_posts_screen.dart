import '../features/growth/growth_screen.dart';
import '../features/growth/growth_api.dart';
import 'dart:async';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:cached_network_image/cached_network_image.dart';
import '../models/reporter_post.dart';
import '../state/app_state.dart';
import '../theme/app_theme.dart';
import '../services/api_service.dart';
import 'submission_status_screen.dart';

class MyPostsScreen extends StatefulWidget {
  const MyPostsScreen({super.key});

  @override
  State<MyPostsScreen> createState() => _MyPostsScreenState();
}

class _MyPostsScreenState extends State<MyPostsScreen> {
  String _selectedFilter =
      'all'; // 'all', 'pending', 'approved', 'published', 'rejected'
  bool _isLoading = true;
  bool _activeGrowth = false;
  int? _postsEpoch;
  List<ReporterPost> _posts = [];

  /// Cursor for the next page (from `meta.next`); null when all are loaded.
  String? _nextCursor;
  bool _loadingMore = false;

  /// Bumped on every fresh load so a late page from an old filter is dropped.
  int _generation = 0;

  @override
  void initState() {
    super.initState();
    _fetchSubmissions();
    AppState.instance.refreshReporterDashboard();
  }

  Future<void> _fetchSubmissions() async {
    final generation = ++_generation;
    final api = GrowthApi();
    _activeGrowth = false;
    unawaited(api.available().then((enabled) {
      if (mounted && api.current && generation == _generation) {
        setState(() => _activeGrowth = enabled);
      }
    }));
    setState(() {
      _isLoading = true;
      _loadingMore = false;
    });
    unawaited(AppState.instance.refreshReporterDashboard());
    try {
      final page = await ApiService.instance.getReporterSubmissionsPage(
        status: _selectedFilter == 'all' ? null : _selectedFilter,
      );
      if (mounted && generation == _generation) {
        setState(() {
          _postsEpoch = api.epoch;
          _posts = page.posts;
          _nextCursor = page.nextCursor;
          _isLoading = false;
        });
        if (_selectedFilter == 'all') {
          AppState.instance.syncReporterPosts(page.posts);
        }
      }
    } catch (_) {
      if (mounted && generation == _generation) {
        setState(() {
          _posts = [];
          _nextCursor = null;
          _isLoading = false;
        });
      }
    }
  }

  /// Next page, appended. Only the cursor is sent — never `page=2`.
  Future<void> _loadMore() async {
    final cursor = _nextCursor;
    if (cursor == null || _loadingMore || _isLoading) return;
    final generation = _generation;
    setState(() => _loadingMore = true);
    try {
      final page = await ApiService.instance.getReporterSubmissionsPage(
        status: _selectedFilter == 'all' ? null : _selectedFilter,
        cursor: cursor,
      );
      if (!mounted || generation != _generation) return;
      final seen = _posts.map((p) => p.id).toSet();
      setState(() {
        _posts = [..._posts, ...page.posts.where((p) => seen.add(p.id))];
        _nextCursor = page.nextCursor;
        _loadingMore = false;
      });
    } catch (_) {
      // Keep what is loaded; scrolling again retries.
      if (mounted && generation == _generation) {
        setState(() => _loadingMore = false);
      }
    }
  }

  Color _statusColor(PostStatus status) {
    switch (status) {
      case PostStatus.approved:
        return const Color(0xFF10B981);
      case PostStatus.published:
        return const Color(0xFF3B82F6);
      case PostStatus.rejected:
        return const Color(0xFFE8412B);
      case PostStatus.pending:
        return const Color(0xFFE8A312);
    }
  }

  String _statusLabel(PostStatus status) {
    switch (status) {
      case PostStatus.approved:
        return 'ఆమోదించబడింది · +1 టోకెన్';
      case PostStatus.published:
        return 'ప్రచురించబడింది';
      case PostStatus.rejected:
        return 'తిరస్కరించబడింది';
      case PostStatus.pending:
        return 'సమీక్షలో ఉంది';
    }
  }

  String _emptyMessage(String filter) {
    switch (filter) {
      case 'pending':
        return 'ప్రస్తుతం సమీక్షలో ఎలాంటి వార్తలు లేవు.';
      case 'approved':
        return 'ప్రచురణ కోసం ఎదురుచూస్తున్న ఆమోదిత వార్తలు లేవు.';
      case 'published':
        return 'ఇంకా ప్రచురించబడిన వార్తలు లేవు.';
      case 'rejected':
        return 'తిరస్కరించబడిన వార్తలు ఏవీ లేవు.';
      default:
        return 'మీరు ఇంకా ఎలాంటి వార్తలను పోస్ట్ చేయలేదు.';
    }
  }

  Widget _buildFilterBar(bool isDark, int Function(String) countFor) {
    final filters = [
      {'key': 'all', 'label': 'అన్నీ', 'color': AppColors.primary},
      {'key': 'pending', 'label': 'పెండింగ్', 'color': const Color(0xFFE8A312)},
      {
        'key': 'approved',
        'label': 'ఆమోదించబడినవి',
        'color': const Color(0xFF10B981)
      },
      {
        'key': 'published',
        'label': 'ప్రచురించబడినవి',
        'color': const Color(0xFF3B82F6)
      },
      {
        'key': 'rejected',
        'label': 'తిరస్కరించబడినవి',
        'color': const Color(0xFFE8412B)
      },
    ];

    return Container(
      height: 52,
      padding: const EdgeInsets.symmetric(vertical: 8),
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        padding: const EdgeInsets.symmetric(horizontal: 16),
        itemCount: filters.length,
        separatorBuilder: (_, __) => const SizedBox(width: 8),
        itemBuilder: (context, index) {
          final f = filters[index];
          final key = f['key'] as String;
          final label = f['label'] as String;
          final color = f['color'] as Color;
          final isSelected = _selectedFilter == key;
          final count = countFor(key);

          return GestureDetector(
            onTap: () {
              if (_selectedFilter != key) {
                HapticFeedback.selectionClick();
                setState(() => _selectedFilter = key);
                _fetchSubmissions();
              }
            },
            child: AnimatedContainer(
              duration: const Duration(milliseconds: 200),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
              decoration: BoxDecoration(
                color: isSelected
                    ? color.withValues(alpha: isDark ? 0.25 : 0.15)
                    : (isDark
                        ? Colors.white.withValues(alpha: 0.05)
                        : Colors.black.withValues(alpha: 0.04)),
                borderRadius: BorderRadius.circular(20),
                border: Border.all(
                  color: isSelected
                      ? color
                      : (isDark ? Colors.white12 : Colors.black12),
                  width: isSelected ? 1.5 : 1,
                ),
              ),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    label,
                    style: TextStyle(
                      fontSize: 12.5,
                      fontWeight:
                          isSelected ? FontWeight.w700 : FontWeight.w500,
                      color: isSelected
                          ? color
                          : (isDark ? Colors.white70 : Colors.black87),
                    ),
                  ),
                  if (count > 0) ...[
                    const SizedBox(width: 6),
                    Container(
                      padding: const EdgeInsets.symmetric(
                          horizontal: 6, vertical: 1.5),
                      decoration: BoxDecoration(
                        color: isSelected
                            ? color
                            : (isDark ? Colors.white24 : Colors.black12),
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: Text(
                        '$count',
                        style: TextStyle(
                          fontSize: 10,
                          fontWeight: FontWeight.bold,
                          color: isSelected
                              ? Colors.white
                              : (isDark ? Colors.white70 : Colors.black54),
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          );
        },
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final isDark = Theme.of(context).brightness == Brightness.dark;

    return AnimatedBuilder(
      animation: AppState.instance,
      builder: (context, _) {
        int countFor(String filter) {
          switch (filter) {
            case 'pending':
              return AppState.instance.pendingCount;
            case 'approved':
              return AppState.instance.approvedCount;
            case 'published':
              return AppState.instance.publishedCount;
            case 'rejected':
              return AppState.instance.rejectedCount;
            default:
              return AppState.instance.totalSubmissionsCount;
          }
        }

        final List<ReporterPost> displayPosts;
        if (_posts.isNotEmpty) {
          displayPosts = _selectedFilter == 'all'
              ? _posts
              : _posts.where((p) => p.status.name == _selectedFilter).toList();
        } else {
          final localPosts = AppState.instance.reporterPosts;
          displayPosts = _selectedFilter == 'all'
              ? localPosts
              : localPosts
                  .where((p) => p.status.name == _selectedFilter)
                  .toList();
        }

        return Scaffold(
          backgroundColor:
              isDark ? const Color(0xFF121212) : AppColors.background,
          appBar: AppBar(
            title: const Text('నా వార్తలు'),
            actions: [
              IconButton(
                icon: const Icon(Icons.refresh),
                onPressed: _fetchSubmissions,
              ),
            ],
          ),
          body: Column(
            children: [
              _buildFilterBar(isDark, countFor),
              Expanded(
                child: _isLoading &&
                        _posts.isEmpty &&
                        AppState.instance.reporterPosts.isEmpty
                    ? const Center(
                        child:
                            CircularProgressIndicator(color: AppColors.primary))
                    : displayPosts.isEmpty
                        ? Center(
                            child: Padding(
                              padding:
                                  const EdgeInsets.symmetric(horizontal: 32),
                              child: Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  Icon(
                                    _selectedFilter == 'rejected'
                                        ? Icons.check_circle_outline
                                        : Icons.inbox_outlined,
                                    size: 48,
                                    color: AppColors.textMuted
                                        .withValues(alpha: 0.5),
                                  ),
                                  const SizedBox(height: 12),
                                  Text(
                                    _emptyMessage(_selectedFilter),
                                    textAlign: TextAlign.center,
                                    style: const TextStyle(
                                        color: AppColors.textMuted,
                                        fontSize: 14),
                                  ),
                                ],
                              ),
                            ),
                          )
                        : RefreshIndicator(
                            onRefresh: _fetchSubmissions,
                            color: AppColors.primary,
                            // Near the end of the list, fetch the next
                            // cursor page.
                            child: NotificationListener<ScrollNotification>(
                              onNotification: (n) {
                                if (n.metrics.extentAfter < 400) _loadMore();
                                return false;
                              },
                              child: ListView.separated(
                                physics: const AlwaysScrollableScrollPhysics(),
                                padding: const EdgeInsets.all(16),
                                itemCount: displayPosts.length +
                                    (_loadingMore ? 1 : 0),
                                separatorBuilder: (_, __) =>
                                    const SizedBox(height: 12),
                                itemBuilder: (context, index) {
                                  if (index >= displayPosts.length) {
                                    return const Padding(
                                      padding:
                                          EdgeInsets.symmetric(vertical: 12),
                                      child: Center(
                                        child: SizedBox(
                                          width: 22,
                                          height: 22,
                                          child: CircularProgressIndicator(
                                              strokeWidth: 2,
                                              color: AppColors.primary),
                                        ),
                                      ),
                                    );
                                  }
                                  final post = displayPosts[index];
                                  // Tap → backend status, next action, review note.
                                  return GestureDetector(
                                    key: ValueKey('my_post_${post.id}'),
                                    behavior: HitTestBehavior.opaque,
                                    onTap: post.id.isEmpty
                                        ? null
                                        : () => Navigator.of(context)
                                            .push(MaterialPageRoute(
                                              builder: (_) =>
                                                  SubmissionStatusScreen(
                                                submissionId: post.id,
                                                initialTitle: post.caption,
                                              ),
                                            ))
                                            .then((_) => _fetchSubmissions()),
                                    child: Container(
                                      padding: const EdgeInsets.all(12),
                                      decoration: BoxDecoration(
                                        color: Theme.of(context).brightness ==
                                                Brightness.dark
                                            ? Colors.white
                                                .withValues(alpha: 0.05)
                                            : Colors.white,
                                        borderRadius: BorderRadius.circular(14),
                                        boxShadow: [
                                          BoxShadow(
                                            color: Colors.black
                                                .withValues(alpha: 0.05),
                                            blurRadius: 8,
                                            offset: const Offset(0, 3),
                                          ),
                                        ],
                                      ),
                                      child: Row(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                          ClipRRect(
                                            borderRadius:
                                                BorderRadius.circular(10),
                                            child: Stack(
                                              children: [
                                                post.mediaUrl.isNotEmpty
                                                    ? CachedNetworkImage(
                                                        imageUrl: post.mediaUrl,
                                                        width: 72,
                                                        height: 72,
                                                        fit: BoxFit.cover,
                                                        errorWidget:
                                                            (_, __, ___) =>
                                                                Container(
                                                          width: 72,
                                                          height: 72,
                                                          color: Colors
                                                              .grey.shade300,
                                                          child: const Icon(
                                                              Icons
                                                                  .image_not_supported,
                                                              size: 24),
                                                        ),
                                                      )
                                                    : Container(
                                                        width: 72,
                                                        height: 72,
                                                        color: Colors
                                                            .grey.shade300,
                                                        child: const Icon(
                                                            Icons.article,
                                                            size: 24),
                                                      ),
                                                if (post.type == PostType.video)
                                                  Container(
                                                    width: 72,
                                                    height: 72,
                                                    color: Colors.black26,
                                                    child: const Icon(
                                                        Icons
                                                            .play_arrow_rounded,
                                                        color: Colors.white),
                                                  ),
                                              ],
                                            ),
                                          ),
                                          const SizedBox(width: 12),
                                          Expanded(
                                            child: Column(
                                              crossAxisAlignment:
                                                  CrossAxisAlignment.start,
                                              children: [
                                                Text(
                                                  post.caption,
                                                  maxLines: 2,
                                                  overflow:
                                                      TextOverflow.ellipsis,
                                                  style: const TextStyle(
                                                      fontWeight:
                                                          FontWeight.w700,
                                                      fontSize: 13.5),
                                                ),
                                                const SizedBox(height: 4),
                                                Text(
                                                  '${post.category} · ${_timeAgo(post.submittedAt)}',
                                                  style: const TextStyle(
                                                      fontSize: 11.5,
                                                      color:
                                                          AppColors.textMuted),
                                                ),
                                                const SizedBox(height: 8),
                                                Container(
                                                  padding: const EdgeInsets
                                                      .symmetric(
                                                      horizontal: 8,
                                                      vertical: 3),
                                                  decoration: BoxDecoration(
                                                    color: _statusColor(
                                                            post.status)
                                                        .withValues(
                                                            alpha: 0.12),
                                                    borderRadius:
                                                        BorderRadius.circular(
                                                            20),
                                                  ),
                                                  child: Text(
                                                    _statusLabel(post.status),
                                                    style: TextStyle(
                                                      fontSize: 10.5,
                                                      fontWeight:
                                                          FontWeight.w700,
                                                      color: _statusColor(
                                                          post.status),
                                                    ),
                                                  ),
                                                ),
                                                if (post.status ==
                                                        PostStatus.approved ||
                                                    post.status ==
                                                        PostStatus.published)
                                                  StoryActions(
                                                      key: ValueKey(post.id),
                                                      id: post.id,
                                                      title: post.caption,
                                                      earn: _activeGrowth &&
                                                          _posts.isNotEmpty &&
                                                          _postsEpoch ==
                                                              AppState.instance
                                                                  .accountEpoch),
                                                if (post.status ==
                                                        PostStatus.rejected &&
                                                    post.rejectionReason !=
                                                        null &&
                                                    post.rejectionReason!
                                                        .isNotEmpty) ...[
                                                  const SizedBox(height: 6),
                                                  Container(
                                                    padding:
                                                        const EdgeInsets.all(8),
                                                    decoration: BoxDecoration(
                                                      color: Colors.red
                                                          .withValues(
                                                              alpha: 0.08),
                                                      borderRadius:
                                                          BorderRadius.circular(
                                                              8),
                                                      border: Border.all(
                                                          color: Colors.red
                                                              .withValues(
                                                                  alpha: 0.2)),
                                                    ),
                                                    child: Row(
                                                      children: [
                                                        const Icon(
                                                            Icons.info_outline,
                                                            color: Colors
                                                                .redAccent,
                                                            size: 14),
                                                        const SizedBox(
                                                            width: 6),
                                                        Expanded(
                                                          child: Text(
                                                            'కారణం: ${post.rejectionReason}',
                                                            style:
                                                                const TextStyle(
                                                              fontSize: 11,
                                                              fontWeight:
                                                                  FontWeight
                                                                      .w600,
                                                              color: Colors
                                                                  .redAccent,
                                                            ),
                                                          ),
                                                        ),
                                                      ],
                                                    ),
                                                  ),
                                                ],
                                              ],
                                            ),
                                          ),
                                        ],
                                      ),
                                    ),
                                  );
                                },
                              ),
                            ),
                          ),
              ),
            ],
          ),
        );
      },
    );
  }

  String _timeAgo(DateTime time) {
    final diff = DateTime.now().difference(time);
    if (diff.inMinutes < 60) return '${diff.inMinutes} నిమిషాల కిందట';
    if (diff.inHours < 24) return '${diff.inHours} గంటల కిందట';
    return '${diff.inDays} రోజుల కిందట';
  }
}
