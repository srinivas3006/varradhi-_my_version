import 'package:flutter/material.dart';
import '../services/app_rating_service.dart';

Future<bool> openRatingListing(BuildContext context, bool telugu) async {
  final opened = await AppRatingService.instance.openListing();
  if (!opened && context.mounted) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(telugu
            ? 'Google Play తెరవలేకపోయాం. మళ్లీ ప్రయత్నించండి.'
            : 'Could not open Google Play. Please try again.')));
  }
  return opened;
}

/// This is a store link, separate from the system-managed review flow.
class RatingInvitation extends StatefulWidget {
  const RatingInvitation({super.key, required this.telugu});
  final bool telugu;

  @override
  State<RatingInvitation> createState() => _RatingInvitationState();
}

class _RatingInvitationState extends State<RatingInvitation> {
  bool _opening = false;
  double _drag = 0;

  void _dismiss() {
    if (ModalRoute.of(context)?.isCurrent == true) Navigator.of(context).pop();
  }

  Future<void> _rate() async {
    if (_opening) return;
    setState(() => _opening = true);
    final opened = await openRatingListing(context, widget.telugu);
    if (!mounted) return;
    setState(() => _opening = false);
    if (opened) _dismiss();
  }

  @override
  Widget build(BuildContext context) {
    final te = widget.telugu;
    final dark = Theme.of(context).brightness == Brightness.dark;
    final ink = dark ? Colors.white : const Color(0xff301821);
    const accent = Color(0xffbd1033);
    return Scaffold(
      body: GestureDetector(
        behavior: HitTestBehavior.opaque,
        onVerticalDragStart: (_) => _drag = 0,
        onVerticalDragUpdate: (d) => _drag += d.delta.dy,
        onVerticalDragEnd: (d) {
          if (_drag < -48 || (d.primaryVelocity ?? 0) < -500) _dismiss();
        },
        child: DecoratedBox(
          decoration: BoxDecoration(
              gradient: LinearGradient(
                  begin: Alignment.topCenter,
                  end: Alignment.bottomCenter,
                  colors: dark
                      ? const [Color(0xff361d2c), Color(0xff14141e)]
                      : const [
                          Color(0xffffede0),
                          Color(0xfffffbf7),
                          Colors.white
                        ])),
          child: SafeArea(
            child: Column(children: [
              Align(
                  alignment: Alignment.centerRight,
                  child: IconButton(
                      tooltip:
                          MaterialLocalizations.of(context).closeButtonTooltip,
                      onPressed: _dismiss,
                      icon: const Icon(Icons.close_rounded))),
              Expanded(child: LayoutBuilder(builder: (context, box) {
                return SingleChildScrollView(
                    physics: const ClampingScrollPhysics(),
                    child: ConstrainedBox(
                        constraints: BoxConstraints(minHeight: box.maxHeight),
                        child: Center(
                            child: Container(
                                constraints:
                                    const BoxConstraints(maxWidth: 430),
                                padding:
                                    const EdgeInsets.symmetric(horizontal: 28),
                                child: Column(
                                    mainAxisSize: MainAxisSize.min,
                                    children: [
                                      DecoratedBox(
                                          decoration: BoxDecoration(
                                              borderRadius:
                                                  BorderRadius.circular(24),
                                              boxShadow: const [
                                                BoxShadow(
                                                    color: Color(0x36ef4927),
                                                    blurRadius: 32,
                                                    offset: Offset(0, 10))
                                              ]),
                                          child: ClipRRect(
                                              borderRadius:
                                                  BorderRadius.circular(22),
                                              child: Image.asset(
                                                  'assets/images/logo.png',
                                                  width: 92,
                                                  height: 92,
                                                  excludeFromSemantics: true))),
                                      const SizedBox(height: 32),
                                      Text(
                                          te
                                              ? 'వారధి న్యూస్‌కు రేటింగ్ ఇవ్వండి'
                                              : 'Rate Vaaradhi News',
                                          textAlign: TextAlign.center,
                                          style: TextStyle(
                                              fontSize: 24,
                                              height: 1.35,
                                              fontWeight: FontWeight.w800,
                                              color: ink)),
                                      const SizedBox(height: 14),
                                      Text(
                                          te
                                              ? 'మీ అనుభవాన్ని Google Playలో పంచుకోండి. మీ అభిప్రాయం వారధిని మెరుగుపరచడంలో మాకు సహాయపడుతుంది.'
                                              : 'Share your experience on Google Play. Your feedback helps us improve Vaaradhi.',
                                          textAlign: TextAlign.center,
                                          style: TextStyle(
                                              fontSize: 16,
                                              height: 1.55,
                                              color:
                                                  ink.withValues(alpha: .8))),
                                      const SizedBox(height: 32),
                                      FilledButton.icon(
                                          key: const Key('rating_open_store'),
                                          onPressed: _opening ? null : _rate,
                                          style: FilledButton.styleFrom(
                                              backgroundColor: accent,
                                              foregroundColor: Colors.white,
                                              minimumSize: const Size(0, 52),
                                              padding:
                                                  const EdgeInsets.symmetric(
                                                      horizontal: 22,
                                                      vertical: 12)),
                                          icon: const Icon(
                                              Icons.open_in_new_rounded,
                                              size: 20),
                                          label: Text(
                                              te
                                                  ? 'Google Playలో రేట్ చేయండి'
                                                  : 'Rate on Google Play',
                                              textAlign: TextAlign.center)),
                                      const SizedBox(height: 8),
                                      TextButton(
                                          onPressed: _dismiss,
                                          style: TextButton.styleFrom(
                                              foregroundColor: ink),
                                          child: Text(
                                              te ? 'తర్వాత' : 'Maybe later')),
                                    ])))));
              })),
              const Icon(Icons.keyboard_double_arrow_up_rounded),
              Padding(
                  padding: const EdgeInsets.fromLTRB(16, 2, 16, 18),
                  child: Text(
                      te
                          ? 'దాటవేయడానికి పైకి స్వైప్ చేయండి'
                          : 'Swipe up to skip',
                      textAlign: TextAlign.center)),
            ]),
          ),
        ),
      ),
    );
  }
}
