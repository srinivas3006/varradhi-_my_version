import 'package:material_ui/material_ui.dart';
import '../../data/models/admin_report_model.dart';
import '../../data/repositories/admin_ugc_repository.dart';
import 'admin_load_status.dart';

class AdminReportsController extends ChangeNotifier {
  static const _requestTimeout = Duration(seconds: 8);
  final AdminUgcRepository _repository = AdminUgcRepository();

  final List<AdminReportModel> _items = [];
  AdminLoadStatus _status = AdminLoadStatus.initial;
  String? _errorMessage;
  String? _nextCursor;
  bool _hasMore = true;
  bool _isFetching = false;

  String statusFilter = 'ALL';

  /// Which queue is on screen. Actions always go to this queue's endpoints.
  AdminReportSource source = AdminReportSource.citizen;

  void setSource(AdminReportSource value) {
    if (value == source) return;
    source = value;
    _items.clear();
    _nextCursor = null;
    _hasMore = true;
    loadInitial();
  }

  List<AdminReportModel> get items => List.unmodifiable(_items);
  AdminLoadStatus get status => _status;
  String? get errorMessage => _errorMessage;
  bool get hasMore => _hasMore;

  /// Set when the source/filter changes while a request is in flight; the
  /// stale response is dropped and the current queue loads afterwards.
  bool _reloadPending = false;

  Future<void> loadInitial() async {
    if (_isFetching) {
      _reloadPending = true;
      return;
    }
    _isFetching = true;
    _status = AdminLoadStatus.loading;
    _errorMessage = null;
    notifyListeners();

    final requestedSource = source;
    final requestedFilter = statusFilter;
    try {
      final response = await _repository
          .getReports(
              status: requestedFilter == 'ALL' ? null : requestedFilter,
              source: requestedSource)
          .timeout(_requestTimeout);
      if (requestedSource != source || requestedFilter != statusFilter) {
        _reloadPending = true;
        return;
      }
      _items
        ..clear()
        ..addAll(response.items);
      _nextCursor = response.next;
      _hasMore = response.hasMore;
      _status = _items.isEmpty ? AdminLoadStatus.empty : AdminLoadStatus.loaded;
    } catch (e) {
      _errorMessage = 'నివేదికలు లోడ్ కాలేదు. కనెక్షన్ చూసి మళ్లీ ప్రయత్నించండి.';
      _status = AdminLoadStatus.error;
    } finally {
      _isFetching = false;
      notifyListeners();
      if (_reloadPending) {
        _reloadPending = false;
        loadInitial();
      }
    }
  }

  Future<void> loadMore() async {
    if (_isFetching || !_hasMore || _nextCursor == null) return;
    // After a failure the scroll listener keeps arriving. Wait for an
    // explicit retryLoadMore() rather than re-requesting on every scroll.
    if (_status == AdminLoadStatus.error) return;
    _isFetching = true;
    _status = AdminLoadStatus.loadingMore;
    notifyListeners();

    try {
      final requestedSource = source;
      final response = await _repository
          .getReports(
              cursor: _nextCursor,
              status: statusFilter == 'ALL' ? null : statusFilter,
              source: requestedSource)
          .timeout(_requestTimeout);
      // A page from the other queue must never be appended here.
      if (requestedSource != source) {
        _status = AdminLoadStatus.loaded;
        return;
      }
      _items.addAll(response.items);
      _nextCursor = response.next;
      _hasMore = response.hasMore;
      _status = AdminLoadStatus.loaded;
    } catch (e) {
      // Reporting `loaded` claimed the page had arrived. The cursor was never
      // advanced and _hasMore stayed true, so the scroll listener re-fired
      // loadMore on every scroll — repeated silent requests against a failing
      // endpoint, while the list simply stopped growing.
      _errorMessage = e.toString();
      _status = AdminLoadStatus.error;
    } finally {
      _isFetching = false;
      notifyListeners();
      if (_reloadPending) {
        _reloadPending = false;
        loadInitial();
      }
    }
  }

  /// Retries the page that failed, after [loadMore] surfaced an error.
  Future<void> retryLoadMore() async {
    if (_status != AdminLoadStatus.error) return;
    _errorMessage = null;
    _status = AdminLoadStatus.loaded;
    notifyListeners();
    await loadMore();
  }

  Future<void> refresh() => loadInitial();

  void setStatusFilter(String status) {
    statusFilter = status;
    loadInitial();
  }

  Future<void> reviewReport(String id) async {
    await _repository.reviewReport(id, source: source);
    final index = _items.indexWhere((e) => e.id == id);
    if (index != -1) {
      final old = _items[index];
      _items[index] = AdminReportModel(
        id: old.id,
        status: 'REVIEWED',
        reason: old.reason,
        targetSubmissionId: old.targetSubmissionId,
        targetSubmissionTitle: old.targetSubmissionTitle,
        reporterNote: old.reporterNote,
        reporterEmail: old.reporterEmail,
        createdAt: old.createdAt,
      );
      notifyListeners();
    }
  }

  Future<void> dismissReport(String id) async {
    await _repository.dismissReport(id, source: source);
    final index = _items.indexWhere((e) => e.id == id);
    if (index != -1) {
      final old = _items[index];
      _items[index] = AdminReportModel(
        id: old.id,
        status: 'DISMISSED',
        reason: old.reason,
        targetSubmissionId: old.targetSubmissionId,
        targetSubmissionTitle: old.targetSubmissionTitle,
        reporterNote: old.reporterNote,
        reporterEmail: old.reporterEmail,
        createdAt: old.createdAt,
      );
      notifyListeners();
    }
  }
}
