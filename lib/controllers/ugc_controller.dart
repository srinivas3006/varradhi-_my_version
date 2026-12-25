import 'dart:async';
import 'dart:convert';
import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' hide Category;
import 'package:flutter/widgets.dart' show BuildContext;
import '../core/errors/app_exception.dart';
import '../core/errors/ugc_error.dart';
import '../core/utils/media_picker_helper.dart';
import '../core/utils/log_safe.dart';
import '../core/utils/media_validator.dart';
import '../models/category.dart';
import '../models/reporter_post.dart';
import '../models/ugc_draft.dart';
import '../repositories/ugc_draft_repository.dart';
import '../repositories/ugc_repository.dart';
import '../services/api_service.dart';
import '../services/location_permission_coordinator.dart';
import '../state/app_state.dart';

/// Production controller managing Citizen Reporter (UGC) lifecycle,
/// media validation, multipart upload progress, draft persistence,
/// bounded retries, and cancellation.
class UgcController extends ChangeNotifier {
  final UgcRepository _ugcRepository;
  final UgcDraftRepository _draftRepository;
  final MediaPickerHelper _pickerHelper;

  final Future<List<Category>> Function() _categoriesLoader;

  UgcController({
    UgcRepository? ugcRepository,
    UgcDraftRepository? draftRepository,
    MediaPickerHelper? pickerHelper,
    Future<List<Category>> Function()? categoriesLoader,
  })  : _ugcRepository = ugcRepository ?? UgcRepository.instance,
        _draftRepository = draftRepository ?? UgcDraftRepository.instance,
        _pickerHelper = pickerHelper ?? MediaPickerHelper(),
        _categoriesLoader =
            categoriesLoader ?? ApiService.instance.getCategories;

  // Form State
  PostType _type = PostType.image;

  /// Category slug from GET /api/v1/categories/ — never a hard-coded name.
  String _category = '';
  List<Category> _categories = const [];
  bool _categoriesLoading = false;

  // Story location. GPS coordinates always come from the device; the place
  // names default to the app location and the reporter may correct them.
  bool _locationEdited = false;
  String _village = '';
  String _subdistrict = '';
  String _district = '';
  String _stateName = '';
  String _title = '';
  String _description = '';
  List<String> _selectedImagePaths = [];
  List<String> _selectedVideoPaths = [];

  // Process & Upload State
  UgcUploadStatus _status = UgcUploadStatus.idle;
  double _uploadProgress = 0.0;
  String? _errorMessage;
  UgcErrorKind? _errorKind;
  String? _submissionId;

  /// Persisted before POST /submit/. Remains until creation is confirmed or
  /// definitively rejected; an empty lookup does not prove rejection.
  DateTime? _unconfirmedSubmitAt;
  bool _keepRejectedDraft = false;
  String? _unconfirmedTitle;
  String? _unconfirmedMobile;
  String? _unconfirmedForm;

  String get _formKey => jsonEncode([
        _title.trim(),
        _description.trim(),
        _category,
        _type.name,
        _type == PostType.image ? _selectedImagePaths : _selectedVideoPaths,
      ]);
  CancelToken? _cancelToken;

  // Draft recovery flag
  UgcDraft? _pendingDraft;
  List<String> _missingFilesWarning = [];

  // Getters
  PostType get type => _type;
  String get category => _category;
  String get title => _title;
  String get description => _description;
  List<String> get selectedImagePaths => List.unmodifiable(_selectedImagePaths);
  List<String> get selectedVideoPaths => List.unmodifiable(_selectedVideoPaths);
  String? get selectedVideoPath =>
      _selectedVideoPaths.isEmpty ? null : _selectedVideoPaths.first;
  UgcUploadStatus get status => _status;
  double get uploadProgress => _uploadProgress;
  String? get errorMessage => _errorMessage;

  /// Kind of the last backend failure, so the screen can react (open
  /// verification, disable the button) without parsing messages.
  UgcErrorKind? get errorKind => _errorKind;
  String? get submissionId => _submissionId;

  /// The submission that just finished uploading, for status tracking.
  String? _lastCompletedSubmissionId;
  String? get lastCompletedSubmissionId => _lastCompletedSubmissionId;

  /// Uploads are off: backend said daily limit reached or uploader blocked.
  bool get isUploadRestricted =>
      AppState.instance.isUgcDailyLimitActive ||
      AppState.instance.isUgcUploaderBlocked;

  static String _t(String te, String en) =>
      AppState.instance.language == 'Telugu' ? te : en;

  static String get dailyLimitMessage => _t(
      'ఈరోజు అప్‌లోడ్ పరిమితి పూర్తయింది. రేపు మళ్లీ ప్రయత్నించండి.',
      'Daily upload limit reached. You can post again tomorrow.');

  static String get blockedMessage => _t(
      'మీ ఖాతా నుండి వార్తలు పంపడం నిలిపివేయబడింది. సహాయం కోసం సపోర్ట్‌ను సంప్రదించండి.',
      'Uploading is blocked for your account. Please contact support.');
  UgcDraft? get pendingDraft => _pendingDraft;
  List<String> get missingFilesWarning =>
      List.unmodifiable(_missingFilesWarning);

  bool get isSubmittingOrUploading =>
      _status == UgcUploadStatus.preparing ||
      _status == UgcUploadStatus.submitting ||
      _status == UgcUploadStatus.uploading;

  bool get hasUnsavedChanges =>
      _title.trim().isNotEmpty ||
      _description.trim().isNotEmpty ||
      _selectedImagePaths.isNotEmpty ||
      _selectedVideoPaths.isNotEmpty;

  // Setters & Form Mutators
  void setType(PostType newType) {
    if (_type == newType) return;
    _type = newType;
    if (_type == PostType.image) {
      _selectedVideoPaths.clear();
    } else {
      _selectedImagePaths.clear();
    }
    _errorMessage = null;
    notifyListeners();
    _autoSaveDraft();
  }

  void setCategory(String newCategory) {
    _category = newCategory;
    notifyListeners();
    _autoSaveDraft();
  }

  static final _teluguScript = RegExp(r'[ఀ-౿]');

  /// The story's language when the reporter has not picked one: `te` for
  /// Telugu script; otherwise the reporter's own news language, else their
  /// app language. (It used to be `en` for any text without Telugu letters,
  /// so a Telugu reader's Spotlight — which asks for lang=te — hid an
  /// approved post typed in English letters.)
  @visibleForTesting
  static String submissionLanguage(String title, String description,
      {String? fallback}) {
    if (_teluguScript.hasMatch('$title $description')) return 'te';
    final f = (fallback ??
            AppState.instance.contentLanguage ??
            AppState.instance.uiLanguageCode)
        .toLowerCase();
    return f == 'en' ? 'en' : 'te';
  }

  /// Picked by the reporter (`te` / `en`); null = [submissionLanguage].
  String? _language;

  /// The language the story is sent with — and so which readers see it.
  String get language => _language ?? submissionLanguage(_title, _description);

  bool get languagePicked => _language != null;

  void setLanguage(String code) {
    final c = code.toLowerCase() == 'en' ? 'en' : 'te';
    if (_language == c) return;
    _language = c;
    notifyListeners();
  }

  List<Category> get categories => List.unmodifiable(_categories);
  bool get categoriesLoading => _categoriesLoading;

  /// Loads the live categories (active ones, in admin order) and keeps the
  /// current choice when it is still offered. A draft saved by an older
  /// build holds a name like "Local"; that is matched to its slug.
  Future<void> loadCategories() async {
    if (_categoriesLoading) return;
    _categoriesLoading = true;
    notifyListeners();
    try {
      final all = await _categoriesLoader();
      _categories = all
          .where((c) => c.isActive && c.slug.trim().isNotEmpty)
          .toList()
        ..sort((a, b) => a.order.compareTo(b.order));
    } catch (_) {
      _categories = const [];
    }
    _categoriesLoading = false;
    _category = _matchCategory(_category);
    notifyListeners();
  }

  String _matchCategory(String wanted) {
    if (_categories.isEmpty) return wanted;
    final w = wanted.trim().toLowerCase();
    for (final c in _categories) {
      if (c.slug.toLowerCase() == w || c.name.trim().toLowerCase() == w) {
        return c.slug;
      }
    }
    for (final c in _categories) {
      if (c.slug.toLowerCase() == 'local') return c.slug;
    }
    return _categories.first.slug;
  }

  // --- Story location ---

  bool get locationEdited => _locationEdited;
  String get village => _locationEdited ? _village : AppState.instance.village;
  String get subdistrict =>
      _locationEdited ? _subdistrict : AppState.instance.subdistrict;
  String get district =>
      _locationEdited ? _district : AppState.instance.district;
  String get stateName =>
      _locationEdited ? _stateName : AppState.instance.stateName;
  bool get hasGpsFix =>
      AppState.instance.latitude != null && AppState.instance.longitude != null;

  /// "Village, Mandal, District, State" with empty parts left out.
  String get locationLabel => [village, subdistrict, district, stateName]
      .map((p) => p.trim())
      .where((p) => p.isNotEmpty)
      .toSet()
      .join(', ');

  /// The reporter corrects where the story happened. Only this post
  /// changes — the app's own location stays as it is.
  void setLocation({
    required String village,
    required String subdistrict,
    required String district,
    required String stateName,
  }) {
    _locationEdited = true;
    _village = village.trim();
    _subdistrict = subdistrict.trim();
    _district = district.trim();
    _stateName = stateName.trim();
    notifyListeners();
    _autoSaveDraft();
  }

  /// Back to the GPS / app location.
  void resetLocation() {
    _locationEdited = false;
    _language = null;
    notifyListeners();
    _autoSaveDraft();
  }

  /// Moves a photo (drag to reorder). Upload order follows this list.
  void moveImage(int from, int to) {
    if (from < 0 || from >= _selectedImagePaths.length) return;
    final item = _selectedImagePaths.removeAt(from);
    _selectedImagePaths.insert(to.clamp(0, _selectedImagePaths.length), item);
    notifyListeners();
    _autoSaveDraft();
  }

  /// After "Submission not found.": the old id is gone on the server. Only
  /// on the reporter's tap is it dropped, so the next submit creates a new
  /// one — never silently.
  void startNewSubmission() {
    _submissionId = null;
    _unconfirmedSubmitAt = null;
    _errorKind = null;
    _errorMessage = null;
    _status = UgcUploadStatus.idle;
    notifyListeners();
    _autoSaveDraft();
  }

  void setTitle(String newTitle) {
    _title = newTitle;
    notifyListeners();
    _autoSaveDraft();
  }

  void setDescription(String newDescription) {
    _description = newDescription;
    notifyListeners();
    _autoSaveDraft();
  }

  // --- Media Selection ---

  Future<void> pickPhotoFromCamera() async {
    final xFile = await _pickerHelper.pickPhotoFromCamera();
    if (xFile != null) {
      if (_selectedImagePaths.length < MediaValidator.maxMediaItems) {
        _selectedImagePaths.add(xFile.path);
      } else {
        _errorMessage =
            'Maximum ${MediaValidator.maxMediaItems} photos are allowed.';
      }
      notifyListeners();
      _autoSaveDraft();
    }
  }

  Future<void> pickPhotosFromGallery() async {
    final remainingSlots =
        MediaValidator.maxMediaItems - _selectedImagePaths.length;
    if (remainingSlots <= 0) {
      _errorMessage = 'Maximum ${MediaValidator.maxMediaItems} photos reached.';
      notifyListeners();
      return;
    }

    final xFiles =
        await _pickerHelper.pickPhotosFromGallery(maxItems: remainingSlots);
    if (xFiles.isNotEmpty) {
      for (final f in xFiles) {
        if (_selectedImagePaths.length < MediaValidator.maxMediaItems &&
            !_selectedImagePaths.contains(f.path)) {
          _selectedImagePaths.add(f.path);
        }
      }
      _errorMessage = null;
      notifyListeners();
      _autoSaveDraft();
    }
  }

  Future<void> recordVideoFromCamera() async {
    if (_selectedVideoPaths.length >= MediaValidator.maxMediaItems) {
      _errorMessage = 'Maximum ${MediaValidator.maxMediaItems} videos reached.';
      notifyListeners();
      return;
    }
    final file = await _pickerHelper.recordVideoFromCamera();
    if (file != null) await _addVideos([file.path]);
  }

  Future<void> pickVideoFromGallery() async {
    final remaining = MediaValidator.maxMediaItems - _selectedVideoPaths.length;
    if (remaining <= 0) {
      _errorMessage = 'Maximum ${MediaValidator.maxMediaItems} videos reached.';
      notifyListeners();
      return;
    }
    final files =
        await _pickerHelper.pickVideosFromGallery(maxItems: remaining);
    if (files.isNotEmpty) await _addVideos(files.map((f) => f.path).toList());
  }

  Future<void> _addVideos(List<String> paths) async {
    final combined = {..._selectedVideoPaths, ...paths}.toList();
    final validation = await MediaValidator.validateVideosBatch(combined);
    if (!validation.isValid) {
      _errorMessage = validation.errorMessage;
    } else {
      _selectedVideoPaths = combined;
      _errorMessage = null;
      _autoSaveDraft();
    }
    notifyListeners();
  }

  void removeVideoAt(int index) {
    if (index < 0 || index >= _selectedVideoPaths.length) return;
    _selectedVideoPaths.removeAt(index);
    notifyListeners();
    _autoSaveDraft();
  }

  void moveVideo(int from, int to) {
    if (from == to ||
        from < 0 ||
        to < 0 ||
        from >= _selectedVideoPaths.length ||
        to >= _selectedVideoPaths.length) {
      return;
    }
    _selectedVideoPaths.insert(to, _selectedVideoPaths.removeAt(from));
    notifyListeners();
    _autoSaveDraft();
  }

  void removeImageAt(int index) {
    if (index >= 0 && index < _selectedImagePaths.length) {
      _selectedImagePaths.removeAt(index);
      notifyListeners();
      _autoSaveDraft();
    }
  }

  void clearMedia() {
    _selectedImagePaths.clear();
    _selectedVideoPaths.clear();
    notifyListeners();
    _autoSaveDraft();
  }

  // --- Draft Management ---

  Future<void> checkForPendingDraft() async {
    final draft = await _draftRepository.loadDraft();
    if (draft != null && draft.hasContent) {
      _pendingDraft = draft;
      notifyListeners();
    }
  }

  Future<void> restorePendingDraft() async {
    if (_pendingDraft == null) return;
    final draft = _pendingDraft!;

    _title = draft.title;
    _description = draft.description;
    _category = _matchCategory(draft.category);
    _locationEdited = draft.locationEdited;
    if (_locationEdited) {
      _village = draft.village ?? '';
      _subdistrict = draft.subdistrict ?? '';
      _district = draft.district ?? '';
      _stateName = draft.stateName ?? '';
    }
    _type =
        draft.type.toUpperCase() == 'VIDEO' ? PostType.video : PostType.image;
    _submissionId = draft.submissionId;
    _keepRejectedDraft = draft.uploadStatus == UgcUploadStatus.failed;
    _unconfirmedSubmitAt = draft.unconfirmedSubmitAt;
    _unconfirmedTitle = draft.unconfirmedTitle ?? draft.title.trim();
    _unconfirmedMobile = draft.mobile;

    // Validate local files
    final missing = await draft.findMissingFiles();
    _missingFilesWarning = missing;

    if (_type == PostType.image) {
      _selectedImagePaths =
          draft.filePaths.where((p) => !missing.contains(p)).toList();
      _selectedVideoPaths.clear();
    } else {
      _selectedVideoPaths =
          draft.filePaths.where((p) => !missing.contains(p)).toList();
      _selectedImagePaths.clear();
    }

    _pendingDraft = null;
    _unconfirmedForm = draft.unconfirmedForm ?? _formKey;
    notifyListeners();
  }

  void dismissPendingDraft() {
    _pendingDraft = null;
    notifyListeners();
  }

  /// Completely resets the form and controller state after an upload completes
  /// or when starting fresh, ensuring the screen never holds stale news items.
  Future<void> reset() async {
    _title = '';
    _description = '';
    _selectedImagePaths.clear();
    _selectedVideoPaths.clear();
    _category = '';
    _type = PostType.image;
    _locationEdited = false;
    _language = null;
    _village = '';
    _subdistrict = '';
    _district = '';
    _stateName = '';
    _keepRejectedDraft = false;
    _status = UgcUploadStatus.idle;
    _uploadProgress = 0.0;
    _errorMessage = null;
    _errorKind = null;
    _submissionId = null;
    _unconfirmedSubmitAt = null;
    _unconfirmedMobile = null;
    _unconfirmedForm = null;
    _unconfirmedTitle = null;
    _lastCompletedSubmissionId = null;
    _pendingDraft = null;
    _missingFilesWarning.clear();
    await _draftRepository.clearDraft();
    notifyListeners();
  }

  Future<void> discardDraft() async {
    await reset();
  }

  void _autoSaveDraft() {
    // Ordinary drafts are not kept: the post screen always opens clean.
    // Uncertain creation and unfinished uploads survive reopening. For an
    // unfinished upload the backend has already
    // created the submission (submission_id) but the media did not finish.
    // That must survive an app restart, or the retry would create a
    // duplicate submission (backend handover: keep submission_id, never
    // recreate).
    final id = _submissionId;
    if (!_keepRejectedDraft &&
        (id == null || id.isEmpty) &&
        _unconfirmedSubmitAt == null) {
      return;
    }
    _draftRepository.saveDraft(_recoveryDraft());
  }

  UgcDraft _recoveryDraft() => UgcDraft(
        title: _title,
        description: _description,
        category: _category,
        type: _type == PostType.image ? 'IMAGE' : 'VIDEO',
        filePaths:
            _type == PostType.image ? _selectedImagePaths : _selectedVideoPaths,
        submissionId: _submissionId,
        unconfirmedSubmitAt: _unconfirmedSubmitAt,
        unconfirmedTitle: _unconfirmedTitle,
        unconfirmedForm: _unconfirmedForm,
        uploadStatus: _status,
        locationLat: AppState.instance.latitude?.toString(),
        locationLon: AppState.instance.longitude?.toString(),
        village: village,
        subdistrict: subdistrict,
        district: district,
        stateName: stateName,
        locationEdited: _locationEdited,
        mobile: _unconfirmedMobile ?? AppState.instance.ugcVerifiedMobile,
      );

  /// On opening the post screen: brings back an unfinished upload (one with
  /// a backend submission_id or an uncertain POST) so retry reconciles first. Any
  /// other leftover draft is dropped — the screen opens clean.
  Future<bool> resumeUnfinishedUpload() async {
    final owner = AppState.instance.accountEpoch;
    final draft = await _draftRepository.loadDraft();
    if (owner != AppState.instance.accountEpoch) return false;
    final id = draft?.submissionId;
    if (draft == null ||
        ((id == null || id.isEmpty) &&
            draft.unconfirmedSubmitAt == null &&
            draft.uploadStatus != UgcUploadStatus.failed)) {
      if (draft != null) await _draftRepository.clearDraft();
      return false;
    }
    _pendingDraft = draft;
    await restorePendingDraft();
    _status = UgcUploadStatus.failed;
    notifyListeners();
    return true;
  }

  // --- Location Requirement ---

  /// Citizen reports need real GPS coordinates (manual admin-area selection
  /// is not enough — see the "prevent fake coordinates" check below), so
  /// this is a genuine strong-permission moment: it shows the reader why
  /// before asking, via [LocationPermissionCoordinator]'s sheet, rather than
  /// popping the native dialog with no context.
  Future<bool> ensureLocationAvailable(BuildContext context,
      {bool refresh = false}) async {
    if (!refresh &&
        AppState.instance.latitude != null &&
        AppState.instance.longitude != null) {
      return true;
    }
    final applied = await LocationPermissionCoordinator.requestCurrentLocation(
      context,
      reason: LocationPromptReason.post,
    );
    final hasCoords = AppState.instance.latitude != null &&
        AppState.instance.longitude != null;
    if (!applied || !hasCoords) {
      _errorMessage = 'దయచేసి GPS ద్వారా మీ ప్రాంతాన్ని గుర్తించండి.';
      notifyListeners();
      return false;
    }
    notifyListeners();
    return true;
  }

  // --- Submission & Upload Pipeline ---

  /// Primary action called when the user taps Submit or Retry.
  Future<bool> submitNews(BuildContext context) async {
    final owner = AppState.instance.accountEpoch;
    if (isSubmittingOrUploading || _status == UgcUploadStatus.completed) {
      return false;
    }
    _errorKind = null;

    // 0. Backend-imposed restrictions: don't hammer the server.
    if (AppState.instance.isUgcUploaderBlocked) {
      _status = UgcUploadStatus.failed;
      _errorKind = UgcErrorKind.uploaderBlocked;
      _errorMessage = blockedMessage;
      notifyListeners();
      return false;
    }
    if (AppState.instance.isUgcDailyLimitActive) {
      _status = UgcUploadStatus.failed;
      _errorKind = UgcErrorKind.dailyLimitReached;
      _errorMessage = dailyLimitMessage;
      notifyListeners();
      return false;
    }

    // 1. Form Validation
    if (_title.trim().isEmpty) {
      _errorMessage = 'దయచేసి వార్త శీర్షికను (Title) నమోదు చేయండి.';
      notifyListeners();
      return false;
    }
    if (_description.trim().isEmpty) {
      _errorMessage =
          'దయచేసి వార్త పూర్తి వివరాలను (Description) నమోదు చేయండి.';
      notifyListeners();
      return false;
    }

    // 2. Media Selection & Validation
    if (_type == PostType.image && _selectedImagePaths.isEmpty) {
      _errorMessage = 'దయచేసి కనీసం ఒక ఫోటోను జతపరచండి.';
      notifyListeners();
      return false;
    }
    if (_type == PostType.video && _selectedVideoPaths.isEmpty) {
      _errorMessage = 'దయచేసి వీడియోను జతపరచండి.';
      notifyListeners();
      return false;
    }

    _status = UgcUploadStatus.preparing;
    _errorMessage = null;
    notifyListeners();

    if (_type == PostType.image) {
      final validation =
          await MediaValidator.validateImagesBatch(_selectedImagePaths);
      if (!validation.isValid) {
        _status = UgcUploadStatus.failed;
        _errorMessage = validation.errorMessage;
        notifyListeners();
        return false;
      }
    } else {
      final validation =
          await MediaValidator.validateVideosBatch(_selectedVideoPaths);
      if (!validation.isValid) {
        _status = UgcUploadStatus.failed;
        _errorMessage = validation.errorMessage;
        notifyListeners();
        return false;
      }
    }

    // 3. Location Verification (Prevent fake coordinates)
    if (!context.mounted) {
      _status = UgcUploadStatus.failed;
      notifyListeners();
      return false;
    }
    final hasLoc = await ensureLocationAvailable(context);
    if (!hasLoc) {
      _status = UgcUploadStatus.failed;
      notifyListeners();
      return false;
    }

    // 4a. Verified UGC mobile. Only the backend-returned 10-digit number is
    // ever sent — never +91, never the profile phone, never a placeholder.
    if (!AppState.instance.uploadVerified) {
      _status = UgcUploadStatus.verificationRequired;
      _errorKind = UgcErrorKind.mobileNotVerified;
      _errorMessage = null;
      notifyListeners();
      return false;
    }
    if (owner != AppState.instance.accountEpoch) return false;
    final mobile = AppState.instance.ugcVerifiedMobile;
    // Backend enums are uppercase (content_type TEXT|IMAGE|VIDEO, media_type
    // IMAGE|VIDEO|SHORT_VIDEO); lowercase fails serializer validation.
    final mediaType = _type == PostType.image ? 'IMAGE' : 'VIDEO';

    // 4-pre. The last submit timed out, so it may have been created. Never
    // re-POST blindly (it is not idempotent): look for it in My Submissions
    // first and continue with that id if it is there.
    final unconfirmedAt = _unconfirmedSubmitAt;
    if ((_submissionId == null || _submissionId!.isEmpty) &&
        unconfirmedAt != null) {
      _status = UgcUploadStatus.submitting;
      notifyListeners();
      try {
        final existing = await _ugcRepository.findRecentSubmission(
          title: _unconfirmedTitle ?? _title.trim(),
          since: unconfirmedAt.subtract(const Duration(minutes: 2)),
        );
        // Absence is not proof of rejection: the first request may still
        // commit. Never create another submission while its outcome is unknown.
        if (existing == null ||
            _unconfirmedMobile != mobile ||
            _unconfirmedForm != _formKey ||
            _unconfirmedTitle != _title.trim()) {
          throw StateError('Previous submission is not confirmed.');
        }
        if (owner != AppState.instance.accountEpoch) return false;
        _submissionId = existing;
        _unconfirmedSubmitAt = null;
        await _draftRepository.saveRecoveryDraft(_recoveryDraft());
      } catch (_) {
        _status = UgcUploadStatus.failed;
        _errorKind = UgcErrorKind.network;
        _errorMessage = _t(
            'మునుపటి సమర్పణ స్థితి ఇంకా నిర్ధారణ కాలేదు. కొత్తగా సమర్పించే ముందు నా సమర్పణలు తనిఖీ చేయండి.',
            'The previous submission is not confirmed yet. Check My Submissions before starting another.');
        notifyListeners();
        return false;
      }
    }

    // 4. Submission creation (POST /api/v1/ugc/submit/) if submissionId doesn't exist
    if (_submissionId == null || _submissionId!.isEmpty) {
      _status = UgcUploadStatus.submitting;
      notifyListeners();

      final attemptAt = DateTime.now();
      _unconfirmedSubmitAt = attemptAt;
      _unconfirmedTitle = _title.trim();
      _unconfirmedMobile = mobile;
      _unconfirmedForm = _formKey;
      try {
        // Write ahead: process death after sending must not allow a fresh POST.
        await _draftRepository.saveRecoveryDraft(_recoveryDraft());
      } catch (_) {
        _unconfirmedSubmitAt = null;
        _status = UgcUploadStatus.failed;
        _errorMessage = 'Could not save recovery state. Please try again.';
        notifyListeners();
        return false;
      }
      try {
        final submissionPayload = {
          'mobile': mobile,
          'title': _title.trim(),
          'description': _description.trim(),
          if (_category.trim().isNotEmpty) 'category': _category.trim(),
          // Lowercase code of what the reporter wrote, so the story shows
          // up under that language's feed (backend contract).
          'language': language,
          'content_type': mediaType,
          'media_url': '',
          'thumbnail_url': '',
          // 6 decimals (~10 cm): backend decimal fields reject the phone's
          // full-precision doubles.
          'location_lat': AppState.instance.latitude!.toStringAsFixed(6),
          'location_lon': AppState.instance.longitude!.toStringAsFixed(6),
          'village': village,
          'subdistrict': subdistrict,
          'district': district,
          'state': stateName,
          'country': 'India',
        };

        // Field names and enum values only — never the full mobile.
        debugPrint('[UgcSubmit] content_type=$mediaType '
            'category=${submissionPayload['category'] ?? '-'} '
            'mobile=${LogSafe.maskMobile(mobile)} '
            'lat/lon=${submissionPayload['location_lat'] != null}/'
            '${submissionPayload['location_lon'] != null} '
            'fields=${submissionPayload.keys.join(',')}');
        if (owner != AppState.instance.accountEpoch) return false;
        final response = await _ugcRepository.submitPost(submissionPayload);
        if (owner != AppState.instance.accountEpoch) return false;
        _submissionId =
            (response['submission_id'] ?? response['id'])?.toString();
        if (_submissionId?.trim().isNotEmpty == true) {
          _unconfirmedSubmitAt = null;
        }
        await _draftRepository.saveRecoveryDraft(_recoveryDraft());
      } catch (e) {
        // No response (timeout / dropped connection): the server may still
        // have created it. The next attempt checks before re-posting.
        if (owner != AppState.instance.accountEpoch) return false;
        final failure = UgcApiError.from(e);
        // Only a definitive client rejection clears the write-ahead marker.
        // 5xx, connection loss, cancellation and malformed replies are uncertain.
        final code = failure.statusCode;
        if (code != null && code >= 400 && code < 500 && code != 408) {
          _unconfirmedSubmitAt = null;
          _keepRejectedDraft = true;
          _status = UgcUploadStatus.failed;
          await _draftRepository.saveDraft(_recoveryDraft());
        }

        return _failFromBackend(
            e,
            _t('వార్తను సమర్పించడం విఫలమైంది. దయచేసి మళ్ళీ ప్రయత్నించండి.',
                'Could not submit the news. Please try again.'));
      }
    }

    // If server created submission, proceed to media upload
    if (_submissionId == null || _submissionId!.isEmpty) {
      _status = UgcUploadStatus.failed;
      _errorMessage =
          'సర్వర్ నుండి రిఫరెన్స్ ఐడీ రాలేదు. దయచేసి మళ్ళీ ప్రయత్నించండి.';
      notifyListeners();
      return false;
    }

    // 5. Multipart Media Upload (POST /api/v1/ugc/upload-media/) with Progress & Cancel
    _status = UgcUploadStatus.uploading;
    _uploadProgress = 0.0;
    _cancelToken = CancelToken();
    notifyListeners();

    if (owner != AppState.instance.accountEpoch) return false;
    try {
      if (_type == PostType.image) {
        if (_selectedImagePaths.length == 1) {
          await _ugcRepository.uploadMedia(
            submissionId: _submissionId!,
            mobile: mobile,
            mediaType: mediaType,
            filePath: _selectedImagePaths.first,
            onSendProgress: _onSendProgress,
            cancelToken: _cancelToken,
          );
        } else {
          await _ugcRepository.uploadMediaBatch(
            submissionId: _submissionId!,
            mobile: mobile,
            filePaths: _selectedImagePaths,
            mediaTypes: List.filled(_selectedImagePaths.length, mediaType),
            onSendProgress: _onSendProgress,
            cancelToken: _cancelToken,
          );
        }
      } else if (_selectedVideoPaths.length == 1) {
        await _ugcRepository.uploadMedia(
          submissionId: _submissionId!,
          mobile: mobile,
          mediaType: mediaType,
          filePath: _selectedVideoPaths.first,
          onSendProgress: _onSendProgress,
          cancelToken: _cancelToken,
        );
      } else {
        await _ugcRepository.uploadMediaBatch(
          submissionId: _submissionId!,
          mobile: mobile,
          filePaths: _selectedVideoPaths,
          mediaTypes: List.filled(_selectedVideoPaths.length, mediaType),
          onSendProgress: _onSendProgress,
          cancelToken: _cancelToken,
        );
      }
    } catch (e) {
      if ((e is DioException && CancelToken.isCancel(e)) ||
          (_cancelToken?.isCancelled ?? false)) {
        _status = UgcUploadStatus.cancelled;
        _errorMessage = 'అప్‌లోడ్ రద్దు చేయబడింది.';
        notifyListeners();
        return false;
      }

      if (owner != AppState.instance.accountEpoch) return false;
      // Leave the persisted submission ID intact. Only a reporter action
      // may retry this multipart write after an uncertain response.
      return _failFromBackend(
          e,
          _t('మీడియా అప్‌లోడ్ విఫలమైంది. మళ్లీ ప్రయత్నించండి.',
              'Media upload failed. Please retry the upload.'));
    }
    if (owner != AppState.instance.accountEpoch) return false;

    // 6. Success handling
    _status = UgcUploadStatus.completed;
    _uploadProgress = 1.0;
    unawaited(AppState.instance.clearUgcUploadRestrictions());
    if (mobile.isNotEmpty) {
      unawaited(AppState.instance.markUgcMobileVerified(mobile));
    }
    // Done with this submission: the next story must create a new one, not
    // upload its media into this one.
    final completedId = _submissionId;
    _lastCompletedSubmissionId = _submissionId;
    _submissionId = null;
    _unconfirmedSubmitAt = null;

    // Register local post in AppState for immediate dashboard reflection
    AppState.instance.submitReporterPost(
      id: completedId,
      type: _type,
      caption: _title.trim(),
      category: _category,
      mediaUrl: _type == PostType.image && _selectedImagePaths.isNotEmpty
          ? _selectedImagePaths.first
          : (selectedVideoPath ?? ''),
    );

    // Clear completed draft from disk
    await _draftRepository.clearDraft();

    notifyListeners();
    return true;
  }

  /// Applies the documented frontend action for a failed submit/upload and
  /// returns false so callers can `return _failFromBackend(...)`.
  Future<bool> _failFromBackend(Object e, String fallbackMessage) async {
    final error = UgcApiError.from(e);
    _errorKind = error.kind;
    switch (error.kind) {
      case UgcErrorKind.mobileNotVerified:
        // Backend is the source of truth: drop the stale cache and verify.
        await AppState.instance.clearUgcVerification();
        _status = UgcUploadStatus.verificationRequired;
        _errorMessage = null;
        break;
      case UgcErrorKind.mobileMismatch:
        // The account is bound to a different number than we sent. Re-run
        // verification; the backend will only accept that bound number and
        // hand it back, and the retry then uses it.
        await AppState.instance.clearUgcVerification();
        _status = UgcUploadStatus.verificationRequired;
        _errorMessage = _t(
            'మీ ఖాతా మరో మొబైల్ నంబర్‌తో ధృవీకరించబడింది. దయచేసి ఆ నంబర్‌ను ధృవీకరించండి.',
            'Your account is verified with a different mobile number. Please verify that number.');
        break;
      case UgcErrorKind.nonIndianPhone:
      case UgcErrorKind.tokenMissingPhone:
        // The saved number cannot be used: verify again with Firebase.
        await AppState.instance.clearUgcVerification();
        _status = UgcUploadStatus.verificationRequired;
        _errorMessage = error.kind == UgcErrorKind.nonIndianPhone
            ? _t('దయచేసి సరైన భారతీయ మొబైల్ నంబర్ ఉపయోగించండి.',
                'Please use a valid Indian mobile number.')
            : null;
        break;
      case UgcErrorKind.dailyLimitReached:
        await AppState.instance.markUgcDailyLimitReached();
        _status = UgcUploadStatus.failed;
        _errorMessage = dailyLimitMessage;
        break;
      case UgcErrorKind.uploaderBlocked:
        await AppState.instance.markUgcUploaderBlocked();
        _status = UgcUploadStatus.failed;
        _errorMessage = blockedMessage;
        break;
      case UgcErrorKind.cancelled:
        _status = UgcUploadStatus.cancelled;
        _errorMessage = 'అప్‌లోడ్ రద్దు చేయబడింది.';
        break;
      case UgcErrorKind.submissionNotFound:
        // Never recreate silently: the screen offers "start new submission".
        _status = UgcUploadStatus.failed;
        _errorMessage = _t(
            'ఈ సమర్పణ సర్వర్‌లో కనబడలేదు. మీ డ్రాఫ్ట్ భద్రంగా ఉంది — కొత్త సమర్పణగా పంపవచ్చు.',
            'This submission was not found on the server. Your draft is safe — you can send it as a new submission.');
        break;
      case UgcErrorKind.payloadTooLarge:
        _status = UgcUploadStatus.failed;
        _errorMessage = _t(
            'ఫైల్ చాలా పెద్దది. ఫోటో 5 MB, వీడియో 50 MB లోపు ఉండాలి.',
            'File too large. Photos must be under 5 MB and videos under 50 MB.');
        break;
      case UgcErrorKind.rateLimited:
        _status = UgcUploadStatus.failed;
        _errorMessage = _t(
            'చాలా ఎక్కువ ప్రయత్నాలు. కొద్దిసేపు ఆగి మళ్లీ ప్రయత్నించండి.',
            'Too many attempts. Please wait a moment and try again.');
        break;
      case UgcErrorKind.server:
        _status = UgcUploadStatus.failed;
        _errorMessage = _t(
            'సర్వర్ సమస్య. మీ డ్రాఫ్ట్ భద్రంగా ఉంది, కొద్దిసేపటి తర్వాత మళ్లీ ప్రయత్నించండి.',
            'Server problem. Your draft is saved — please try again shortly.');
        break;
      case UgcErrorKind.sessionExpired:
        _status = UgcUploadStatus.failed;
        _errorMessage = _t(
            'సెషన్ గడువు ముగిసింది. దయచేసి మళ్లీ లాగిన్ అవ్వండి.',
            'Your session expired. Please log in again.');
        break;
      default:
        _status = UgcUploadStatus.failed;
        // The server's own reason (incl. errors.details field lines) when
        // it answered; the friendly fallback only for local failures.
        _errorMessage = (e is AppException ||
                    (e is DioException &&
                        (e.error is AppException || e.response != null))) &&
                error.message.isNotEmpty
            ? error.message
            : fallbackMessage;
    }
    notifyListeners();
    return false;
  }

  void cancelUpload() {
    if (_cancelToken != null && !_cancelToken!.isCancelled) {
      _cancelToken!.cancel('User cancelled upload');
    }
    _status = UgcUploadStatus.cancelled;
    _uploadProgress = 0.0;
    _errorMessage = 'అప్‌లోడ్ రద్దు చేయబడింది.';
    notifyListeners();
  }

  void _onSendProgress(int sent, int total) {
    if (total > 0) {
      _uploadProgress = sent / total;
      notifyListeners();
    }
  }

  @override
  void dispose() {
    _cancelToken?.cancel();
    super.dispose();
  }
}
