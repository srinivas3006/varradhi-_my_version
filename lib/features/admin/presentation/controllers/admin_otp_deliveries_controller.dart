import 'package:material_ui/material_ui.dart';
import '../../data/models/admin_otp_delivery_model.dart';
import '../../data/repositories/admin_ugc_repository.dart';
import 'admin_load_status.dart';

class AdminOtpDeliveriesController extends ChangeNotifier {
  static const _requestTimeout = Duration(seconds: 8);
  final AdminUgcRepository _repository = AdminUgcRepository();

  final List<AdminOtpDeliveryModel> _items = [];
  AdminLoadStatus _status = AdminLoadStatus.initial;
  String? _errorMessage;
  String? _nextCursor;
  bool _hasMore = true;
  bool _isFetching = false;

  String statusFilter = 'ALL';
  String mobileQuery = '';

  AdminLoadStatus get status => _status;
  String? get errorMessage => _errorMessage;
  bool get hasMore => _hasMore;

  List<AdminOtpDeliveryModel> get items {
    Iterable<AdminOtpDeliveryModel> result = _items;
    if (statusFilter != 'ALL') {
      result = result.where((e) => e.status == statusFilter);
    }
    if (mobileQuery.trim().isNotEmpty) {
      result = result.where((e) => e.mobile.contains(mobileQuery.trim()));
    }
    return result.toList();
  }

  Future<void> loadInitial() async {
    if (_isFetching) return;
    _isFetching = true;
    _status = AdminLoadStatus.loading;
    _errorMessage = null;
    notifyListeners();

    try {
      final response = await _repository.getOtpDeliveries(
        status: statusFilter == 'ALL' ? null : statusFilter,
        mobile: mobileQuery.isEmpty ? null : mobileQuery,
      ).timeout(_requestTimeout);
      _items
        ..clear()
        ..addAll(response.items);
      _nextCursor = response.next;
      _hasMore = response.hasMore;
      _status = _items.isEmpty ? AdminLoadStatus.empty : AdminLoadStatus.loaded;
    } catch (e) {
      _errorMessage = 'OTP లాగ్‌లు లోడ్ కాలేదు. కనెక్షన్ చూసి మళ్లీ ప్రయత్నించండి.';
      _status = AdminLoadStatus.error;
    } finally {
      _isFetching = false;
      notifyListeners();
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
      final response = await _repository.getOtpDeliveries(
        cursor: _nextCursor,
        status: statusFilter == 'ALL' ? null : statusFilter,
        mobile: mobileQuery.isEmpty ? null : mobileQuery,
      ).timeout(_requestTimeout);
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
    notifyListeners();
    loadInitial();
  }

  void setMobileQuery(String mobile) {
    mobileQuery = mobile;
    notifyListeners();
  }
}
