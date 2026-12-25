import 'package:flutter/material.dart';
import '../../theme/app_theme.dart';

const creatorAccent = Color(0xFFC62618);

Color creatorMutedSurface(BuildContext context) =>
    Theme.of(context).brightness == Brightness.dark
        ? AppColors.surfaceElevatedDark
        : const Color(0xFFF6F7F9);

/// Presentation primitives only; form state and actions belong to the screen.
class CreatorSection extends StatelessWidget {
  const CreatorSection(
      {super.key,
      required this.number,
      required this.title,
      this.subtitle,
      required this.children});
  final String number, title;
  final String? subtitle;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: colors.surface,
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: colors.outlineVariant.withValues(alpha: .45)),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Container(
              width: 32,
              height: 32,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                  color: AppColors.primary.withValues(alpha: .1),
                  borderRadius: BorderRadius.circular(10)),
              child: Text(number,
                  style: const TextStyle(
                      color: AppColors.primary,
                      fontSize: 12,
                      fontWeight: FontWeight.w800))),
          const SizedBox(width: 12),
          Expanded(
              child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                Text(title,
                    style: TextStyle(
                        fontSize: 16,
                        height: 1.4,
                        fontWeight: FontWeight.w800,
                        color: colors.onSurface)),
                if (subtitle != null) ...[
                  const SizedBox(height: 4),
                  Text(subtitle!,
                      style: TextStyle(
                          fontSize: 12,
                          height: 1.5,
                          color: colors.onSurfaceVariant)),
                ],
              ])),
        ]),
        const SizedBox(height: 20),
        ...children,
      ]),
    );
  }
}

class CreatorOption extends StatelessWidget {
  const CreatorOption(
      {super.key,
      required this.label,
      required this.selected,
      required this.onTap,
      this.icon});
  final String label;
  final bool selected;
  final VoidCallback? onTap;
  final IconData? icon;

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Semantics(
        button: true,
        selected: selected,
        child: Material(
          color: selected ? creatorAccent : creatorMutedSurface(context),
          borderRadius: BorderRadius.circular(16),
          child: InkWell(
              onTap: onTap,
              borderRadius: BorderRadius.circular(16),
              child: Container(
                constraints: const BoxConstraints(minHeight: 56),
                padding:
                    const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
                decoration: BoxDecoration(
                    borderRadius: BorderRadius.circular(16),
                    border: Border.all(
                        color:
                            selected ? creatorAccent : colors.outlineVariant)),
                child: Column(mainAxisSize: MainAxisSize.min, children: [
                  if (icon != null) ...[
                    Icon(icon,
                        size: 24,
                        color:
                            selected ? Colors.white : colors.onSurfaceVariant),
                    const SizedBox(height: 8),
                  ],
                  Text(label,
                      textAlign: TextAlign.center,
                      style: TextStyle(
                          fontSize: 13,
                          height: 1.4,
                          fontWeight: FontWeight.w700,
                          color: selected ? Colors.white : colors.onSurface)),
                ]),
              )),
        ));
  }
}

class CreatorUploadPrompt extends StatelessWidget {
  const CreatorUploadPrompt({super.key, required this.isImage});
  final bool isImage;
  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Padding(
        padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 24),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          Container(
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                  color: AppColors.primary.withValues(alpha: .1),
                  borderRadius: BorderRadius.circular(20)),
              child: Icon(
                  isImage
                      ? Icons.add_photo_alternate_outlined
                      : Icons.video_library_outlined,
                  color: AppColors.primary,
                  size: 30)),
          const SizedBox(height: 16),
          Text(
              isImage
                  ? 'వార్తకు ఫోటోలు జోడించండి'
                  : 'వార్తకు వీడియోలు జోడించండి',
              textAlign: TextAlign.center,
              style: TextStyle(
                  fontSize: 15,
                  height: 1.5,
                  fontWeight: FontWeight.w700,
                  color: colors.onSurface)),
          const SizedBox(height: 6),
          Text('కెమెరా లేదా గ్యాలరీ నుండి ఎంచుకోండి',
              textAlign: TextAlign.center,
              style: TextStyle(
                  fontSize: 12, height: 1.5, color: colors.onSurfaceVariant)),
          const SizedBox(height: 12),
          Text(
              isImage
                  ? 'గరిష్టంగా 10 ఫోటోలు'
                  : 'గరిష్టంగా 10 వీడియోలు · ఒక్కొక్కటి 50MB వరకు',
              textAlign: TextAlign.center,
              style: TextStyle(
                  fontSize: 11, height: 1.5, color: colors.onSurfaceVariant)),
        ]));
  }
}

InputDecoration creatorInputDecoration(BuildContext context, String hint) {
  final colors = Theme.of(context).colorScheme;
  return InputDecoration(
      hintText: hint,
      hintStyle:
          TextStyle(fontSize: 14, height: 1.6, color: colors.onSurfaceVariant),
      filled: true,
      fillColor: creatorMutedSurface(context),
      contentPadding: const EdgeInsets.all(16),
      counterStyle: TextStyle(fontSize: 11, color: colors.onSurfaceVariant),
      border: OutlineInputBorder(borderRadius: BorderRadius.circular(16)),
      enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(16),
          borderSide: BorderSide(color: colors.outlineVariant)),
      focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(16),
          borderSide: const BorderSide(color: AppColors.primary, width: 1.5)));
}
