import 'dart:async';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:video_player/video_player.dart';
import '../core/errors/ugc_error.dart';
import '../core/navigation/auth_guard.dart';
import '../controllers/ugc_controller.dart';
import '../models/reporter_post.dart';
import '../models/ugc_draft.dart';
import '../core/utils/indian_mobile.dart';
import '../theme/app_theme.dart';
import '../state/app_state.dart';
import '../widgets/auth/auth_ui.dart';
import '../widgets/ugc_location_sheet.dart';
import '../widgets/ugc/creator_form_ui.dart';
import '../repositories/ugc_draft_repository.dart';
import 'account_signup_screen.dart';
import 'ugc_phone_verify_screen.dart';
import 'submission_status_screen.dart';

class CreatePostScreen extends StatefulWidget {
  /// For tests; the screen makes its own otherwise.
  final UgcController? controller;

  const CreatePostScreen({super.key, this.controller});

  @override
  State<CreatePostScreen> createState() => _CreatePostScreenState();
}

class _CreatePostScreenState extends State<CreatePostScreen> {
  late final UgcController _controller;
  final _titleController = TextEditingController();
  final _captionController = TextEditingController();
  bool _verificationOpen = false;
  bool _categoriesRequested = false;

  /// True while asking whether this account is already verified.
  bool _checkingVerification = false;
  UgcUploadStatus _lastStatus = UgcUploadStatus.idle;

  @override
  void initState() {
    super.initState();
    _controller = widget.controller ?? UgcController();
    _controller.addListener(_onControllerStateChanged);
    // An upload that stopped half-way (app closed after the submission was
    // created) comes back, so retrying finishes it instead of duplicating.
    _controller.resumeUnfinishedUpload().then((resumed) {
      if (!resumed || !mounted) return;
      _titleController.text = _controller.title;
      _captionController.text = _controller.description;
      ScaffoldMessenger.maybeOf(context)?.showSnackBar(const SnackBar(
        content: Text(
            'పూర్తికాని అప్‌లోడ్ తిరిగి తెరవబడింది — మీడియాను మళ్లీ అప్‌లోడ్ చేయండి.'),
        behavior: SnackBarBehavior.floating,
      ));
    });
    _gate = _currentGate;
    AppState.instance.addListener(_onAppStateChanged);

    _titleController.addListener(() {
      _controller.setTitle(_titleController.text);
    });
    _captionController.addListener(() {
      _controller.setDescription(_captionController.text);
    });

    // New controllers are already empty. Do not reset here: recovery above
    // must finish before any decision to clear an unfinished submission.

    // A guest is not bounced to the login route on open: build() shows the
    // "log in to post news" page, whose button starts login. Once logged in,
    // _onAppStateChanged swaps in the form.
  }

  /// Which of the three screens [build] shows: login, join, or the form.
  (bool, bool) get _currentGate => (
        AppState.instance.isLoggedIn,
        AppState.instance.hasJoinedAsReporter,
      );
  late (bool, bool) _gate;

  /// Rebuilds only when that choice changes — e.g. the reporter check on
  /// login finishes after this tab is already open — not on every AppState
  /// notification.
  void _onAppStateChanged() {
    final next = _currentGate;
    if (next == _gate || !mounted) return;
    if (_gate.$1 && !next.$1) {
      _titleController.clear();
      _captionController.clear();
      unawaited(_controller.reset());
    }
    setState(() => _gate = next);
  }

  void _onControllerStateChanged() {
    if (!mounted) return;
    setState(() {});

    // React to transitions only: the listener also fires on every keystroke.
    final previous = _lastStatus;
    _lastStatus = _controller.status;
    if (previous == _controller.status) return;

    if (_controller.status == UgcUploadStatus.verificationRequired &&
        !_verificationOpen) {
      // Backend rejected the cached mobile (or none is cached): verify, then
      // retry the same submission — the draft and submissionId are kept.
      final notice = _controller.errorMessage;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _verifyThenSubmit(notice: notice);
      });
      return;
    }

    if (_controller.status == UgcUploadStatus.completed) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('వార్త అడ్మిన్ క్యూకు పంపబడింది (పెండింగ్)'),
          backgroundColor: Colors.green,
          behavior: SnackBarBehavior.floating,
        ),
      );
      final submissionId = _controller.lastCompletedSubmissionId;
      final title = _titleController.text.trim();
      _titleController.clear();
      _captionController.clear();
      unawaited(_controller.reset());
      _lastStatus = UgcUploadStatus.idle;
      // Media processes asynchronously (handover §9): open the status screen,
      // which polls until upload_status is READY or FAILED.
      if (submissionId != null && submissionId.isNotEmpty) {
        final route = MaterialPageRoute(
          builder: (_) => SubmissionStatusScreen(
              submissionId: submissionId, initialTitle: title),
        );
        if (!(ModalRoute.of(context)?.isFirst ?? true)) {
          Navigator.of(context).pushReplacement(route);
        } else {
          Navigator.of(context).push(route);
        }
      } else if (!(ModalRoute.of(context)?.isFirst ?? true)) {
        Navigator.of(context).pop();
      }
    }
  }

  Future<bool> _confirmDiscard() async {
    if (_controller.isSubmittingOrUploading) return false;
    if (!_controller.hasUnsavedChanges) {
      return true;
    }
    final discard = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('వార్తను రద్దు చేయాలా?'),
        content: const Text(
            'మీరు నమోదు చేసిన వివరాలు తొలగించబడతాయి. ఇప్పుడు నిష్క్రమించాలనుకుంటున్నారా?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('సవరణ కొనసాగించు'),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child:
                const Text('నిష్క్రమించు', style: TextStyle(color: Colors.red)),
          ),
        ],
      ),
    );
    if (discard == true) {
      _titleController.clear();
      _captionController.clear();
      unawaited(_controller.reset());
      unawaited(UgcDraftRepository.instance.clearDraft());
      return true;
    }
    return false;
  }

  void _onSubmitPressed() {
    if (_checkingVerification ||
        _verificationOpen ||
        _controller.isSubmittingOrUploading) {
      return;
    }
    if (_titleController.text.trim().isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('దయచేసి వార్తకు శీర్షికను నమోదు చేయండి.')),
      );
      return;
    }
    if (_captionController.text.trim().isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
            content: Text('వార్తకు సంబంధించిన సంక్షిప్త వివరణను జోడించండి.')),
      );
      return;
    }
    if (_controller.type == PostType.image &&
        _controller.selectedImagePaths.isEmpty) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('దయచేసి కనీసం ఒక ఫోటోను జతచేయండి.')),
      );
      return;
    }
    if (_controller.type == PostType.video &&
        _controller.selectedVideoPath == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('దయచేసి వీడియోను జతచేయండి.')),
      );
      return;
    }

    _verifyThenSubmit();
  }

  /// Local cache says unverified → verify first. The backend still has the
  /// final word: if submit answers "Mobile number is not verified." the
  /// controller flips to [UgcUploadStatus.verificationRequired] and
  /// [_onControllerStateChanged] reopens verification and retries.
  Future<void> _verifyThenSubmit({String? notice}) async {
    // Already verified for this account (earlier login on this phone, or the
    // server says so): no OTP. Skipped when the backend has just rejected
    // the mobile ([notice] set) — then only a fresh verification will do.
    if (!AppState.instance.uploadVerified && notice == null) {
      setState(() => _checkingVerification = true);
      await AppState.instance.syncUgcVerificationFromServer();
      if (!mounted) return;
      setState(() => _checkingVerification = false);
    }
    if (!AppState.instance.uploadVerified) {
      final verified = await _openVerification(notice: notice);
      if (verified == null || !mounted) return;
    }
    if (!mounted) return;
    await _controller.submitNews(context);
  }

  Future<String?> _openVerification({String? notice}) async {
    if (_verificationOpen) return null;
    _verificationOpen = true;
    try {
      return await UgcPhoneVerifyScreen.open(context, notice: notice);
    } finally {
      _verificationOpen = false;
    }
  }

  void _showMediaPickerSheet() {
    final isImage = _controller.type == PostType.image;
    showModalBottomSheet(
      context: context,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(22)),
      ),
      builder: (ctx) {
        return SafeArea(
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 20, horizontal: 16),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Container(
                  width: 36,
                  height: 4,
                  decoration: BoxDecoration(
                    color: Colors.grey.shade300,
                    borderRadius: BorderRadius.circular(4),
                  ),
                  margin: const EdgeInsets.only(bottom: 16),
                ),
                Text(
                  isImage
                      ? 'వార్తా ఫోటోలను జతచేయండి'
                      : 'వార్తా వీడియోను జతచేయండి',
                  style: const TextStyle(
                      fontSize: 16, fontWeight: FontWeight.bold),
                ),
                const SizedBox(height: 12),
                ListTile(
                  leading: Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: AppColors.primary.withValues(alpha: 0.1),
                      shape: BoxShape.circle,
                    ),
                    child: const Icon(Icons.camera_alt_rounded,
                        color: AppColors.primary),
                  ),
                  title: Text(isImage
                      ? 'కెమెరాతో ఫోటో తీయండి'
                      : 'కెమెరాతో వీడియో రికార్డ్ చేయండి'),
                  subtitle: Text(
                    isImage
                        ? 'స్పష్టమైన ఫోటో తీయండి'
                        : 'గరిష్టంగా 3 నిమిషాల నిడివి',
                    style: const TextStyle(
                        fontSize: 12, color: AppColors.textMuted),
                  ),
                  onTap: () {
                    Navigator.pop(ctx);
                    if (isImage) {
                      _controller.pickPhotoFromCamera();
                    } else {
                      _controller.recordVideoFromCamera();
                    }
                  },
                ),
                ListTile(
                  leading: Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: AppColors.primary.withValues(alpha: 0.1),
                      shape: BoxShape.circle,
                    ),
                    child: const Icon(Icons.photo_library_rounded,
                        color: AppColors.primary),
                  ),
                  title: Text(isImage
                      ? 'గ్యాలరీ నుండి ఫోటో ఎంచుకోండి'
                      : 'గ్యాలరీ నుండి వీడియోలు ఎంచుకోండి'),
                  subtitle: Text(
                    isImage
                        ? 'గరిష్టంగా 10 ఫోటోలు'
                        : 'గరిష్టంగా 10 వీడియోలు · ఒక్కొక్కటి 50MB వరకు',
                    style: const TextStyle(
                        fontSize: 12, color: AppColors.textMuted),
                  ),
                  onTap: () {
                    Navigator.pop(ctx);
                    if (isImage) {
                      _controller.pickPhotosFromGallery();
                    } else {
                      _controller.pickVideoFromGallery();
                    }
                  },
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    if (!AppState.instance.isLoggedIn) {
      return _buildLoginRequired();
    }
    if (!AppState.instance.hasJoinedAsReporter) {
      return _buildReporterOnboarding();
    }
    return _buildUploadForm();
  }

  /// True when this screen was pushed as a route. As the Post tab it is
  /// part of Home, and a close button there would pop Home itself.
  bool get _isSecondaryRoute => !(ModalRoute.of(context)?.isFirst ?? true);

  /// Shown only when there is a route to close.
  AppBar _plainAppBar() => AppBar(
        elevation: 0,
        scrolledUnderElevation: 0,
        backgroundColor: Colors.transparent,
        automaticallyImplyLeading: false,
        leading: _isSecondaryRoute
            ? IconButton(
                icon: const Icon(Icons.close),
                onPressed: () => Navigator.maybePop(context),
              )
            : null,
      );

  /// A guest on the Post tab. Same look as the login screen it leads to —
  /// red brand header, a card lifted over it, a full-width login button and
  /// the "new here?" sign-up action — so the two read as one flow.
  Widget _buildLoginRequired() {
    final telugu = AppState.instance.language == 'Telugu';
    return Scaffold(
      backgroundColor: authBackground(context),
      extendBodyBehindAppBar: true,
      appBar: AppBar(
        title: Text(telugu ? 'పోస్ట్' : 'Post'),
        backgroundColor: Colors.transparent,
        foregroundColor: Colors.white,
        elevation: 0,
        scrolledUnderElevation: 0,
        // As the Post tab there is nothing to go back to; pushed as a
        // route, the usual back arrow shows.
        automaticallyImplyLeading: _isSecondaryRoute,
      ),
      body: SingleChildScrollView(
        key: const Key('post_login_required'),
        child: Column(
          children: [
            AuthBrandHeader(
              icon: Icons.edit_note_rounded,
              topPadding: 60,
              title: telugu ? 'మీరే రిపోర్టర్' : 'Be the reporter',
              subtitle: telugu
                  ? 'మీ ప్రాంత వార్తను వారధిలో పంచుకోండి'
                  : 'Share your local news on Vaaradhi',
            ),
            AuthCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  AuthCardHeading(
                    title: telugu
                        ? 'వార్త పోస్ట్ చేయడానికి లాగిన్ అవ్వండి'
                        : 'Log in to post news',
                    note: telugu
                        ? 'మీ గ్రామం, మండలంలో జరుగుతున్న వార్తలను అందరితో పంచుకోండి.'
                        : 'Share what is happening in your village and mandal.',
                  ),
                  const SizedBox(height: 20),
                  AuthInfoLine(
                    icon: Icons.location_on_outlined,
                    text: telugu
                        ? 'మీ గ్రామం, మండలం వార్తలు నేరుగా పంపండి'
                        : 'Send news from your village and mandal',
                  ),
                  AuthInfoLine(
                    icon: Icons.photo_library_outlined,
                    text: telugu
                        ? 'ఫోటోలు, వీడియోలు జోడించండి'
                        : 'Add photos and videos',
                  ),
                  AuthInfoLine(
                    icon: Icons.verified_outlined,
                    text: telugu
                        ? 'పరిశీలన తర్వాత వారధిలో ప్రచురించబడుతుంది'
                        : 'Published on Vaaradhi after review',
                  ),
                  const SizedBox(height: 12),
                  AuthPrimaryButton(
                    key: const Key('post_login_button'),
                    label: telugu ? 'లాగిన్' : 'Log in',
                    onPressed: () {
                      HapticFeedback.lightImpact();
                      requireAuth(context, () {
                        if (mounted) setState(() {});
                      });
                    },
                  ),
                ],
              ),
            ),
            Transform.translate(
              offset: const Offset(0, -22),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(18, 0, 18, 24),
                child: AuthSecondaryAction(
                  buttonKey: const Key('post_signup_link'),
                  prompt: telugu ? 'కొత్త వారా?' : 'New here?',
                  label: telugu ? 'ఖాతాను సృష్టించండి' : 'Create an account',
                  icon: Icons.person_add_alt_1_rounded,
                  onPressed: () async {
                    await Navigator.push<bool>(
                      context,
                      MaterialPageRoute(
                          builder: (_) => const AccountSignupScreen()),
                    );
                    if (mounted) setState(() {});
                  },
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  /// Which mobile the post will be sent under. Read-only: the UGC mobile is
  /// bound once per account and the backend has no change-mobile flow.
  Widget _buildVerifiedMobileRow() {
    final verified = AppState.instance.uploadVerified;
    final colors = Theme.of(context).colorScheme;
    final dark = Theme.of(context).brightness == Brightness.dark;
    final color = verified
        ? (dark ? const Color(0xFF8FD7AE) : const Color(0xFF246B45))
        : colors.onSurfaceVariant;
    return Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: verified
              ? color.withValues(alpha: .08)
              : creatorMutedSurface(context),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: color.withValues(alpha: .2)),
        ),
        child: Row(
          children: [
            Icon(
                verified ? Icons.verified_rounded : Icons.phone_android_rounded,
                size: 18,
                color: color),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                verified
                    ? 'ధృవీకరించిన మొబైల్: +91 ${IndianMobile.format(AppState.instance.ugcVerifiedMobile)}'
                    : 'మొదటి పోస్ట్‌కు ముందు ఒకసారి మొబైల్ ధృవీకరణ అవసరం',
                style: TextStyle(
                    fontSize: 12.5, fontWeight: FontWeight.w600, color: color),
              ),
            ),
          ],
        ));
  }

  Widget _buildReporterOnboarding() {
    final isDark = Theme.of(context).brightness == Brightness.dark;
    return Scaffold(
      backgroundColor: Theme.of(context).scaffoldBackgroundColor,
      appBar: _plainAppBar(),
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 24.0),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.center,
              children: [
                Container(
                  padding: const EdgeInsets.all(24),
                  decoration: BoxDecoration(
                    color: AppColors.primary.withValues(alpha: 0.1),
                    shape: BoxShape.circle,
                  ),
                  child: const Icon(Icons.campaign_rounded,
                      size: 64, color: AppColors.primary),
                ),
                const SizedBox(height: 32),
                const Text(
                  'రిపోర్టర్‌గా చేరండి',
                  style: TextStyle(fontSize: 28, fontWeight: FontWeight.w800),
                ),
                const SizedBox(height: 16),
                const Text(
                  'మీ చుట్టూ జరుగుతున్న స్థానిక వార్తలు, సంఘటనలు మరియు విశేషాలను అందించి సమాజానికి తోడ్పడండి.',
                  textAlign: TextAlign.center,
                  style: TextStyle(
                      fontSize: 15, color: AppColors.textMuted, height: 1.5),
                ),
                const SizedBox(height: 32),
                Container(
                  padding: const EdgeInsets.all(20),
                  decoration: BoxDecoration(
                    color:
                        isDark ? AppColors.cardDarkSlate : Colors.grey.shade100,
                    borderRadius: BorderRadius.circular(16),
                    border: Border.all(
                        color: isDark ? Colors.white24 : Colors.black12),
                  ),
                  child: Column(
                    children: [
                      const Row(
                        children: [
                          Icon(Icons.monetization_on_rounded,
                              color: Colors.amber, size: 24),
                          SizedBox(width: 12),
                          Expanded(
                            child: Text(
                              'ఆమోదించబడిన ప్రతి వార్తకు పాయింట్లు సంపాదించండి. వాటిని నగదుగా విత్‌డ్రా చేసుకోండి!',
                              style: TextStyle(
                                  fontSize: 14, fontWeight: FontWeight.w600),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 16),
                      Divider(color: isDark ? Colors.white12 : Colors.black12),
                      const SizedBox(height: 16),
                      const Row(
                        children: [
                          Icon(Icons.dashboard_customize_rounded,
                              color: AppColors.primary, size: 24),
                          SizedBox(width: 12),
                          Expanded(
                            child: Text(
                              'మీ వార్తల స్థితిని రిపోర్టర్ డ్యాష్‌బోర్డ్‌లో ట్రాక్ చేయండి.',
                              style: TextStyle(
                                  fontSize: 14, fontWeight: FontWeight.w600),
                            ),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 48),
                SizedBox(
                  width: double.infinity,
                  height: 54,
                  child: ElevatedButton(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: AppColors.primary,
                      foregroundColor: Colors.white,
                      shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(16)),
                    ),
                    onPressed: () {
                      AppState.instance.registerAsReporter();
                      setState(() {});
                    },
                    child: const Text('రిపోర్టింగ్‌ను ప్రారంభించండి',
                        style: TextStyle(
                            fontSize: 16, fontWeight: FontWeight.bold)),
                  ),
                ),
                const SizedBox(height: 24),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildUploadForm() {
    // Categories come from GET /api/v1/categories/ (sent as the slug) —
    // fetched once the form is actually shown, not for the guest page.
    if (!_categoriesRequested) {
      _categoriesRequested = true;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) _controller.loadCategories();
      });
    }
    final isDark = Theme.of(context).brightness == Brightness.dark;
    final hasMedia = (_controller.type == PostType.image &&
            _controller.selectedImagePaths.isNotEmpty) ||
        (_controller.type == PostType.video &&
            _controller.selectedVideoPath != null);

    final isSecondaryRoute = !(ModalRoute.of(context)?.isFirst ?? true);

    final formScaffold = Scaffold(
      backgroundColor: isDark
          ? Theme.of(context).scaffoldBackgroundColor
          : const Color(0xFFF5F6F8),
      appBar: AppBar(
        leading: isSecondaryRoute
            ? IconButton(
                icon: Container(
                  padding: const EdgeInsets.all(6),
                  decoration: BoxDecoration(
                    color: isDark ? Colors.white10 : const Color(0xFFF1F2F5),
                    shape: BoxShape.circle,
                  ),
                  child: Icon(Icons.chevron_left,
                      size: 20, color: Theme.of(context).iconTheme.color),
                ),
                onPressed: () async {
                  if (_controller.hasUnsavedChanges) {
                    final shouldDiscard = await _confirmDiscard();
                    if (shouldDiscard && mounted) {
                      Navigator.pop(context);
                    }
                  } else {
                    Navigator.pop(context);
                  }
                },
              )
            : null,
        title: const Text('వార్తను పోస్ట్ చేయండి',
            style: TextStyle(fontSize: 19, fontWeight: FontWeight.w800)),
        // As a tab there is no back button, and 0 left the title touching
        // the screen edge; line it up with the form's 20px gutter instead.
        titleSpacing: isSecondaryRoute ? 0 : 20,
        centerTitle: false,
        elevation: 0,
        // A hairline once the form scrolls under the header, so cards do
        // not look cut off against a same-colour bar.
        scrolledUnderElevation: 0.6,
        shadowColor: isDark ? Colors.black : Colors.black26,
        surfaceTintColor: Colors.transparent,
        backgroundColor: Theme.of(context).appBarTheme.backgroundColor,
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
          child: Center(
              child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 680),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Padding(
                          padding: const EdgeInsets.fromLTRB(4, 0, 4, 20),
                          child: Text(
                              'మీ ప్రాంతంలో జరుగుతున్న విశేషాలను పంచుకోండి',
                              style: TextStyle(
                                  fontSize: 14,
                                  height: 1.6,
                                  color: Theme.of(context)
                                      .colorScheme
                                      .onSurfaceVariant))),
                      // Missing Local Files Warning
                      if (_controller.missingFilesWarning.isNotEmpty) ...[
                        Container(
                          margin: const EdgeInsets.only(bottom: 14),
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                            color: Colors.orange.withValues(alpha: 0.12),
                            borderRadius: BorderRadius.circular(10),
                            border: Border.all(color: Colors.orange.shade400),
                          ),
                          child: const Row(
                            children: [
                              Icon(Icons.warning_amber_rounded,
                                  color: Colors.orange, size: 20),
                              SizedBox(width: 8),
                              Expanded(
                                child: Text(
                                  'జతచేసిన కొన్ని మీడియా ఫైళ్లు మీ పరికరంలో అందుబాటులో లేవు. దయచేసి వాటిని మళ్లీ జతచేయండి.',
                                  style: TextStyle(
                                      fontSize: 12,
                                      color: Colors.orange,
                                      fontWeight: FontWeight.w500),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],

                      CreatorSection(
                          number: '01',
                          title: 'వార్తా రకం & మీడియా',
                          subtitle: 'మీ వార్తకు ఫోటోలు లేదా వీడియోలు జోడించండి',
                          children: [
                            Row(
                              children: [
                                Expanded(
                                  child: _typeCard(
                                    icon: Icons.photo_library_outlined,
                                    label: 'ఫోటో వార్త',
                                    selected:
                                        _controller.type == PostType.image,
                                    onTap: () =>
                                        _controller.setType(PostType.image),
                                  ),
                                ),
                                const SizedBox(width: 10),
                                Expanded(
                                  child: _typeCard(
                                    icon: Icons.videocam_outlined,
                                    label: 'వీడియో వార్త',
                                    selected:
                                        _controller.type == PostType.video,
                                    onTap: () =>
                                        _controller.setType(PostType.video),
                                  ),
                                ),
                              ],
                            ),
                            const SizedBox(height: 16),

                            // Upload Box
                            GestureDetector(
                              onTap: _controller.isSubmittingOrUploading
                                  ? null
                                  : _showMediaPickerSheet,
                              child: Container(
                                height: hasMedia ? 176 : null,
                                width: double.infinity,
                                decoration: BoxDecoration(
                                  color: hasMedia
                                      ? Colors.black
                                      : creatorMutedSurface(context),
                                  borderRadius: BorderRadius.circular(16),
                                  border: Border.all(
                                      color: isDark
                                          ? Colors.white24
                                          : const Color(0xFFD6D9E0),
                                      style: BorderStyle.solid,
                                      width: 1.5),
                                  image: hasMedia &&
                                          _controller.type == PostType.image
                                      ? DecorationImage(
                                          image: FileImage(File(_controller
                                              .selectedImagePaths.first)),
                                          fit: BoxFit.cover,
                                          colorFilter: ColorFilter.mode(
                                              Colors.black
                                                  .withValues(alpha: 0.3),
                                              BlendMode.darken),
                                        )
                                      : null,
                                ),
                                child: hasMedia
                                    ? Stack(
                                        children: [
                                          // A real first-frame preview of the chosen video.
                                          if (_controller.type ==
                                              PostType.video)
                                            Positioned.fill(
                                              child: ClipRRect(
                                                borderRadius:
                                                    BorderRadius.circular(15),
                                                child: _VideoFramePreview(
                                                    path: _controller
                                                        .selectedVideoPath!),
                                              ),
                                            ),
                                          Positioned(
                                            top: 8,
                                            right: 8,
                                            child: IconButton(
                                              tooltip: 'Remove all media',
                                              onPressed: _controller
                                                      .isSubmittingOrUploading
                                                  ? null
                                                  : _controller.clearMedia,
                                              icon: Container(
                                                padding:
                                                    const EdgeInsets.all(4),
                                                decoration: const BoxDecoration(
                                                  color: Colors.black54,
                                                  shape: BoxShape.circle,
                                                ),
                                                child: const Icon(Icons.close,
                                                    color: Colors.white,
                                                    size: 14),
                                              ),
                                            ),
                                          ),
                                          Positioned(
                                            bottom: 8,
                                            left: 8,
                                            child: Container(
                                              padding:
                                                  const EdgeInsets.symmetric(
                                                      horizontal: 8,
                                                      vertical: 4),
                                              decoration: BoxDecoration(
                                                color: Colors.black54,
                                                borderRadius:
                                                    BorderRadius.circular(20),
                                              ),
                                              child: Text(
                                                  _controller.type ==
                                                          PostType.image
                                                      ? '${_controller.selectedImagePaths.length} ఫోటో(లు)'
                                                      : '${_controller.selectedVideoPaths.length} వీడియో(లు)',
                                                  style: const TextStyle(
                                                      color: Colors.white,
                                                      fontSize: 10,
                                                      fontWeight:
                                                          FontWeight.w600)),
                                            ),
                                          ),
                                          if (_controller.type ==
                                              PostType.video)
                                            const Center(
                                                child: Icon(
                                                    Icons.play_circle_fill,
                                                    color: Colors.white,
                                                    size: 48)),
                                        ],
                                      )
                                    : CreatorUploadPrompt(
                                        isImage:
                                            _controller.type == PostType.image),
                              ),
                            ),

                            // Ordered photo/video previews and individual removal.
                            if ((_controller.type == PostType.image
                                    ? _controller.selectedImagePaths.length
                                    : _controller.selectedVideoPaths.length) >
                                1) ...[
                              const SizedBox(height: 12),
                              Text(
                                'క్రమం మార్చడానికి పట్టుకొని లాగండి · మొదటిది కవర్',
                                style: TextStyle(
                                    fontSize: 11, color: Colors.grey.shade600),
                              ),
                              const SizedBox(height: 6),
                              SizedBox(
                                height: 64,
                                // Upload order follows this strip (long-press and drag).
                                child: ReorderableListView.builder(
                                  key: ValueKey(
                                      _controller.type == PostType.image
                                          ? 'ugc_photo_strip'
                                          : 'ugc_video_strip'),
                                  scrollDirection: Axis.horizontal,
                                  buildDefaultDragHandles: false,
                                  itemCount: _controller.type == PostType.image
                                      ? _controller.selectedImagePaths.length
                                      : _controller.selectedVideoPaths.length,
                                  onReorderItem: (from, to) {
                                    if (_controller.isSubmittingOrUploading) {
                                      return;
                                    }
                                    if (_controller.type == PostType.image) {
                                      _controller.moveImage(from, to);
                                    } else {
                                      _controller.moveVideo(from, to);
                                    }
                                  },
                                  itemBuilder: (context, index) {
                                    final isVideo =
                                        _controller.type == PostType.video;
                                    final path = isVideo
                                        ? _controller.selectedVideoPaths[index]
                                        : _controller.selectedImagePaths[index];
                                    return ReorderableDelayedDragStartListener(
                                      key: ValueKey(path),
                                      index: index,
                                      enabled:
                                          !_controller.isSubmittingOrUploading,
                                      child: Stack(
                                        children: [
                                          Padding(
                                            padding: const EdgeInsets.only(
                                                right: 10),
                                            child: ClipRRect(
                                              borderRadius:
                                                  BorderRadius.circular(8),
                                              child: isVideo
                                                  ? SizedBox(
                                                      width: 64,
                                                      height: 64,
                                                      child: _VideoFramePreview(
                                                          path: path))
                                                  : Image.file(
                                                      File(path),
                                                      width: 64,
                                                      height: 64,
                                                      fit: BoxFit.cover,
                                                    ),
                                            ),
                                          ),
                                          Positioned(
                                            top: 2,
                                            right: 12,
                                            child: IconButton(
                                              tooltip:
                                                  'Remove media ${index + 1}',
                                              onPressed: _controller
                                                      .isSubmittingOrUploading
                                                  ? null
                                                  : () => isVideo
                                                      ? _controller
                                                          .removeVideoAt(index)
                                                      : _controller
                                                          .removeImageAt(index),
                                              icon: Container(
                                                padding:
                                                    const EdgeInsets.all(2),
                                                decoration: const BoxDecoration(
                                                  color: Colors.black87,
                                                  shape: BoxShape.circle,
                                                ),
                                                child: const Icon(Icons.close,
                                                    color: Colors.white,
                                                    size: 12),
                                              ),
                                            ),
                                          ),
                                        ],
                                      ),
                                    );
                                  },
                                ),
                              ),
                            ],
                          ]),
                      CreatorSection(
                          number: '02',
                          title: 'సంఘటన ప్రాంతం',
                          subtitle: 'వార్త జరిగిన ప్రాంతాన్ని నిర్ధారించండి',
                          children: [_buildLocationCard(isDark)]),
                      CreatorSection(
                          number: '03',
                          title: 'వార్త వివరాలు',
                          subtitle: 'శీర్షిక, వర్గం మరియు పూర్తి వివరాలు',
                          children: [
                            const Text('శీర్షిక',
                                style: TextStyle(
                                    fontWeight: FontWeight.w700,
                                    fontSize: 12,
                                    letterSpacing: 0.5)),
                            const SizedBox(height: 10),
                            TextField(
                              controller: _titleController,
                              scrollPadding: const EdgeInsets.all(80),
                              maxLength: 60,
                              enabled: !_controller.isSubmittingOrUploading,
                              style: const TextStyle(
                                  fontSize: 14, fontWeight: FontWeight.w600),
                              decoration: creatorInputDecoration(context,
                                  'ఉదా: సూర్యాపేట రోడ్డు మరమ్మతుల సమాచారం'),
                            ),
                            const SizedBox(height: 16),
                            const Text('వర్గం',
                                style: TextStyle(
                                    fontWeight: FontWeight.w700,
                                    fontSize: 12,
                                    letterSpacing: 0.5)),
                            const SizedBox(height: 12),
                            if (_controller.categories.isEmpty)
                              _controller.categoriesLoading
                                  ? const SizedBox(
                                      height: 32,
                                      child: Align(
                                        alignment: Alignment.centerLeft,
                                        child: SizedBox(
                                            width: 18,
                                            height: 18,
                                            child: CircularProgressIndicator(
                                                strokeWidth: 2)),
                                      ),
                                    )
                                  : TextButton.icon(
                                      key: const Key('ugc_categories_retry'),
                                      onPressed: _controller.loadCategories,
                                      icon: const Icon(Icons.refresh, size: 16),
                                      label: const Text(
                                          'వర్గాలు లోడ్ కాలేదు — మళ్లీ ప్రయత్నించండి'),
                                    )
                            else
                              Wrap(
                                spacing: 8,
                                runSpacing: 10,
                                children: _controller.categories.map((cat) {
                                  final selected =
                                      cat.slug == _controller.category;
                                  return Semantics(
                                      selected: selected,
                                      button: true,
                                      child: InkWell(
                                        borderRadius: BorderRadius.circular(16),
                                        key: Key('ugc_category_${cat.slug}'),
                                        onTap:
                                            _controller.isSubmittingOrUploading
                                                ? null
                                                : () => _controller
                                                    .setCategory(cat.slug),
                                        child: Container(
                                          constraints: const BoxConstraints(
                                              minHeight: 48),
                                          padding: const EdgeInsets.symmetric(
                                              horizontal: 14, vertical: 12),
                                          decoration: BoxDecoration(
                                            color: selected
                                                ? creatorAccent
                                                : creatorMutedSurface(context),
                                            borderRadius:
                                                BorderRadius.circular(16),
                                            border: Border.all(
                                                color: selected
                                                    ? AppColors.primary
                                                    : (isDark
                                                        ? Colors.white24
                                                        : const Color(
                                                            0xFFE7E9EE))),
                                          ),
                                          child: Text(
                                            cat.name.isNotEmpty
                                                ? cat.name
                                                : cat.slug,
                                            style: TextStyle(
                                              fontSize: 13,
                                              height: 1.5,
                                              color: selected
                                                  ? Colors.white
                                                  : (isDark
                                                      ? Colors.white70
                                                      : const Color(
                                                          0xFF5C6273)),
                                              fontWeight: FontWeight.w600,
                                            ),
                                          ),
                                        ),
                                      ));
                                }).toList(),
                              ),
                            const SizedBox(height: 20),
                            const Text('వివరణ',
                                style: TextStyle(
                                    fontWeight: FontWeight.w700,
                                    fontSize: 12,
                                    letterSpacing: 0.5)),
                            const SizedBox(height: 10),
                            TextField(
                              controller: _captionController,
                              scrollPadding: const EdgeInsets.all(80),
                              maxLines: 4,
                              maxLength: 500,
                              enabled: !_controller.isSubmittingOrUploading,
                              style: const TextStyle(fontSize: 13),
                              decoration: creatorInputDecoration(context,
                                  'వార్తకు సంబంధించిన పూర్తి వివరాలను రాయండి...'),
                            ),
                          ]),
                      CreatorSection(
                          number: '04',
                          title: 'భాష & సమర్పణ',
                          subtitle: 'వివరాలు చూసి సమీక్ష కోసం పంపండి',
                          children: [
                            // News language: decides which readers see the story (feeds
                            // filter by lang). Pre-selected, the reporter can change it.
                            const SizedBox(height: 4),
                            const Text('వార్త భాష',
                                style: TextStyle(
                                    fontSize: 13, fontWeight: FontWeight.w700)),
                            const SizedBox(height: 12),
                            Wrap(spacing: 12, runSpacing: 12, children: [
                              for (final (code, label) in const [
                                ('te', 'తెలుగు'),
                                ('en', 'English')
                              ])
                                SizedBox(
                                    width: 112,
                                    child: CreatorOption(
                                        key: Key('ugc_language_$code'),
                                        label: label,
                                        selected: _controller.language == code,
                                        onTap: _controller
                                                .isSubmittingOrUploading
                                            ? null
                                            : () =>
                                                _controller.setLanguage(code))),
                            ]),

                            // Progress Bar & State Display
                            if (_controller.isSubmittingOrUploading) ...[
                              const SizedBox(height: 14),
                              Container(
                                padding: const EdgeInsets.all(14),
                                decoration: BoxDecoration(
                                  color:
                                      AppColors.primary.withValues(alpha: 0.08),
                                  borderRadius: BorderRadius.circular(12),
                                  border: Border.all(
                                      color: AppColors.primary
                                          .withValues(alpha: 0.3)),
                                ),
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(
                                      mainAxisAlignment:
                                          MainAxisAlignment.spaceBetween,
                                      children: [
                                        Expanded(
                                            child: Text(
                                          _controller.status ==
                                                  UgcUploadStatus.preparing
                                              ? 'మీడియా సిద్ధం చేయబడుతోంది...'
                                              : (_controller.status ==
                                                      UgcUploadStatus.submitting
                                                  ? 'వార్త వివరాలు సమర్పించబడుతున్నాయి...'
                                                  : 'మీడియా అప్‌లోడ్ అవుతోంది (${(_controller.uploadProgress * 100).toInt()}%)...'),
                                          style: const TextStyle(
                                              fontSize: 13,
                                              fontWeight: FontWeight.w600,
                                              color: AppColors.primary),
                                        )),
                                        if (_controller.status ==
                                            UgcUploadStatus.uploading)
                                          TextButton(
                                            onPressed: _controller.cancelUpload,
                                            child: const Text('రద్దు చేయి',
                                                style: TextStyle(
                                                    color: Colors.red,
                                                    fontSize: 12,
                                                    fontWeight:
                                                        FontWeight.bold)),
                                          ),
                                      ],
                                    ),
                                    const SizedBox(height: 8),
                                    LinearProgressIndicator(
                                      value: _controller.status ==
                                              UgcUploadStatus.uploading
                                          ? _controller.uploadProgress
                                          : null,
                                      backgroundColor: AppColors.primary
                                          .withValues(alpha: 0.2),
                                      valueColor:
                                          const AlwaysStoppedAnimation<Color>(
                                              AppColors.primary),
                                      borderRadius: BorderRadius.circular(4),
                                    ),
                                  ],
                                ),
                              ),
                            ],

                            if (_controller.errorMessage != null) ...[
                              const SizedBox(height: 12),
                              Container(
                                padding: const EdgeInsets.all(12),
                                decoration: BoxDecoration(
                                  color: Colors.red.withValues(alpha: 0.08),
                                  borderRadius: BorderRadius.circular(10),
                                  border: Border.all(
                                      color: Colors.red.withValues(alpha: 0.3)),
                                ),
                                child: Row(
                                  children: [
                                    const Icon(Icons.error_outline,
                                        color: Colors.red, size: 20),
                                    const SizedBox(width: 8),
                                    Expanded(
                                      child: Text(
                                        _controller.errorMessage!,
                                        style: const TextStyle(
                                            color: Colors.red, fontSize: 12.5),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ],

                            const SizedBox(height: 20),
                            _buildVerifiedMobileRow(),
                            const SizedBox(height: 12),
                            SizedBox(
                              width: double.infinity,
                              child: ElevatedButton(
                                key: const Key('ugc_submit_button'),
                                style: ElevatedButton.styleFrom(
                                  backgroundColor: creatorAccent,
                                  foregroundColor: Colors.white,
                                  minimumSize: const Size.fromHeight(56),
                                  padding: const EdgeInsets.symmetric(
                                      horizontal: 16, vertical: 16),
                                  disabledBackgroundColor:
                                      AppColors.primary.withValues(alpha: 0.4),
                                  disabledForegroundColor: Colors.white,
                                  shape: RoundedRectangleBorder(
                                      borderRadius: BorderRadius.circular(14)),
                                  elevation: 2,
                                  shadowColor:
                                      AppColors.primary.withValues(alpha: 0.4),
                                ),
                                onPressed: _checkingVerification ||
                                        _controller.isSubmittingOrUploading ||
                                        _controller.isUploadRestricted ||
                                        _controller.errorKind ==
                                            UgcErrorKind.submissionNotFound
                                    ? null
                                    : _onSubmitPressed,
                                child: Row(
                                  mainAxisSize: MainAxisSize.min,
                                  children: [
                                    if (_controller
                                        .isSubmittingOrUploading) ...[
                                      const SizedBox(
                                          width: 16,
                                          height: 16,
                                          child: CircularProgressIndicator(
                                              color: Colors.white,
                                              strokeWidth: 2)),
                                      const SizedBox(width: 10),
                                    ],
                                    Flexible(
                                      child: Text(
                                        _submitLabel(),
                                        key: const Key('ugc_submit_label'),
                                        textAlign: TextAlign.center,
                                        style: const TextStyle(
                                            fontSize: 14,
                                            fontWeight: FontWeight.w700),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                            ),
                            if (_controller.errorKind ==
                                    UgcErrorKind.submissionNotFound &&
                                !_controller.isSubmittingOrUploading) ...[
                              const SizedBox(height: 10),
                              SizedBox(
                                width: double.infinity,
                                height: 46,
                                child: OutlinedButton.icon(
                                  key: const Key('ugc_start_new_submission'),
                                  onPressed: _controller.startNewSubmission,
                                  icon: const Icon(Icons.add_circle_outline,
                                      size: 18),
                                  label: const Text('కొత్త సమర్పణగా పంపండి'),
                                  style: OutlinedButton.styleFrom(
                                    foregroundColor: AppColors.primary,
                                    side: const BorderSide(
                                        color: AppColors.primary),
                                    shape: RoundedRectangleBorder(
                                        borderRadius:
                                            BorderRadius.circular(14)),
                                  ),
                                ),
                              ),
                            ],
                            const SizedBox(height: 4),
                          ]),
                    ],
                  ))),
        ),
      ),
    );

    if (isSecondaryRoute) {
      return PopScope(
        canPop: !_controller.hasUnsavedChanges &&
            !_controller.isSubmittingOrUploading,
        onPopInvokedWithResult: (didPop, _) async {
          if (didPop) return;
          final shouldDiscard = await _confirmDiscard();
          if (shouldDiscard && mounted) {
            Navigator.of(context).pop();
          }
        },
        child: formScaffold,
      );
    }

    return formScaffold;
  }

  /// Button text for each step of the handover's flow.
  String _submitLabel() {
    if (_checkingVerification) return 'ధృవీకరణ తనిఖీ చేస్తోంది…';
    final c = _controller;
    switch (c.status) {
      case UgcUploadStatus.preparing:
        return 'మీడియా సిద్ధం చేస్తోంది…';
      case UgcUploadStatus.submitting:
        return 'సమర్పణ సృష్టిస్తోంది…';
      case UgcUploadStatus.uploading:
        final pct = (c.uploadProgress * 100).clamp(0, 100).toInt();
        // Every byte is sent; the server is now checking the media.
        return pct >= 100
            ? 'మీడియా ప్రాసెస్ అవుతోంది…'
            : 'అప్‌లోడ్ అవుతోంది $pct%';
      case UgcUploadStatus.completed:
        return 'సమీక్షకు పంపబడింది';
      default:
        break;
    }
    if (AppState.instance.isUgcUploaderBlocked) {
      return 'అప్‌లోడ్ నిలిపివేయబడింది';
    }
    if (AppState.instance.isUgcDailyLimitActive) {
      return 'రేపు మళ్లీ పోస్ట్ చేయండి';
    }
    if (c.submissionId != null && c.status == UgcUploadStatus.failed) {
      return 'మీడియా అప్‌లోడ్ మళ్లీ ప్రయత్నించండి';
    }
    return AppState.instance.uploadVerified
        ? 'సమీక్ష కోసం సమర్పించండి'
        : 'మొబైల్ నంబర్ ధృవీకరించండి';
  }

  /// Where the story happened: GPS fix + place names, with "Change".
  Widget _buildLocationCard(bool isDark) {
    final hasGps = _controller.hasGpsFix;
    final label = _controller.locationLabel;
    final busy = _controller.isSubmittingOrUploading;
    return InkWell(
      key: const Key('ugc_location_card'),
      borderRadius: BorderRadius.circular(14),
      onTap: busy ? null : _editLocation,
      child: Container(
        padding: const EdgeInsets.fromLTRB(16, 16, 8, 4),
        decoration: BoxDecoration(
          color: creatorMutedSurface(context),
          border: Border.all(
              color: hasGps
                  ? (isDark ? Colors.white24 : const Color(0xFFE7E9EE))
                  : Colors.orange.withValues(alpha: 0.6)),
          borderRadius: BorderRadius.circular(14),
        ),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Icon(hasGps ? Icons.place_rounded : Icons.location_off_outlined,
                color: hasGps ? AppColors.primary : Colors.orange, size: 22),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    label.isNotEmpty ? label : 'ప్రాంతం ఎంచుకోండి',
                    key: const Key('ugc_location_label'),
                    style: const TextStyle(
                        fontSize: 13, fontWeight: FontWeight.w700),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    !hasGps
                        ? 'GPS లొకేషన్ అవసరం — గుర్తించడానికి నొక్కండి'
                        : _controller.locationEdited
                            ? 'మీరు సరిచేసిన ప్రాంతం · GPS జతచేయబడింది'
                            : 'GPS ద్వారా గుర్తించబడింది',
                    style: TextStyle(
                        fontSize: 11,
                        color: hasGps
                            ? Theme.of(context).colorScheme.onSurfaceVariant
                            : Colors.orange),
                  ),
                ],
              ),
            ),
          ]),
          const SizedBox(height: 8),
          Row(mainAxisAlignment: MainAxisAlignment.end, children: [
            if (!hasGps)
              IconButton(
                key: const Key('ugc_location_detect'),
                tooltip: 'GPS',
                onPressed: busy
                    ? null
                    : () => _controller.ensureLocationAvailable(context),
                icon: const Icon(Icons.my_location_rounded,
                    size: 20, color: AppColors.primary),
              ),
            TextButton(
              key: const Key('ugc_location_change'),
              onPressed: busy ? null : _editLocation,
              child: const Text('మార్చు',
                  style: TextStyle(fontWeight: FontWeight.w700)),
            ),
          ]),
        ]),
      ),
    );
  }

  Future<void> _editLocation() async {
    final picked = await UgcLocationSheet.open(
      context,
      UgcPlace(
        village: _controller.village,
        subdistrict: _controller.subdistrict,
        district: _controller.district,
        stateName: _controller.stateName,
      ),
    );
    if (picked == null || !mounted) return;
    if (picked.useGps) {
      _controller.resetLocation();
      // Refresh the fix (and the detected place) from the device.
      await _controller.ensureLocationAvailable(context, refresh: true);
      return;
    }
    _controller.setLocation(
      village: picked.village,
      subdistrict: picked.subdistrict,
      district: picked.district,
      stateName: picked.stateName,
    );
  }

  Widget _typeCard({
    required IconData icon,
    required String label,
    required bool selected,
    required VoidCallback onTap,
  }) =>
      CreatorOption(icon: icon, label: label, selected: selected, onTap: onTap);

  @override
  void dispose() {
    _controller.removeListener(_onControllerStateChanged);
    AppState.instance.removeListener(_onAppStateChanged);
    if (widget.controller == null) _controller.dispose();
    _titleController.dispose();
    _captionController.dispose();
    super.dispose();
  }
}

/// First frame of the picked video, paused, so the reporter sees what
/// they are sending rather than a black box.
class _VideoFramePreview extends StatefulWidget {
  final String path;
  const _VideoFramePreview({required this.path});

  @override
  State<_VideoFramePreview> createState() => _VideoFramePreviewState();
}

class _VideoFramePreviewState extends State<_VideoFramePreview> {
  VideoPlayerController? _video;

  @override
  void initState() {
    super.initState();
    _open();
  }

  @override
  void didUpdateWidget(covariant _VideoFramePreview old) {
    super.didUpdateWidget(old);
    if (old.path != widget.path) {
      _video?.dispose();
      _video = null;
      _open();
    }
  }

  Future<void> _open() async {
    final c = VideoPlayerController.file(File(widget.path));
    _video = c;
    try {
      await c.initialize();
    } catch (_) {
      return; // unreadable file: keep the plain play icon
    }
    if (mounted && _video == c) setState(() {});
  }

  @override
  void dispose() {
    _video?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = _video;
    if (c == null || !c.value.isInitialized) {
      return const ColoredBox(color: Colors.black);
    }
    return ColoredBox(
      color: Colors.black,
      child: Center(
        child: AspectRatio(
          aspectRatio: c.value.aspectRatio,
          child: VideoPlayer(c),
        ),
      ),
    );
  }
}
