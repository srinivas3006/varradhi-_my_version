import 'dart:async';

import 'package:flutter/material.dart';

import '../localization/app_translations.dart';
import '../repositories/feedback_repository.dart';

class FeedbackScreen extends StatefulWidget {
  const FeedbackScreen(
      {super.key, this.repository, this.contentType, this.contentId});
  final FeedbackRepository? repository;
  final String? contentType;
  final String? contentId;
  @override
  State<FeedbackScreen> createState() => _FeedbackScreenState();
}

class _FeedbackScreenState extends State<FeedbackScreen> {
  final _form = GlobalKey<FormState>();
  final _subject = TextEditingController();
  final _message = TextEditingController();
  FeedbackRepository get _repository =>
      widget.repository ?? FeedbackRepository.instance;
  String _type = 'general';
  bool _sending = false;
  String? _error, _reference;
  Map<String, String> _fields = {};
  Timer? _cooldown;

  @override
  void initState() {
    super.initState();
    _watchCooldown();
  }

  void _watchCooldown() {
    _cooldown?.cancel();
    if (_repository.retryIn <= Duration.zero) return;
    _cooldown = Timer.periodic(const Duration(seconds: 1), (timer) {
      if (!mounted) {
        timer.cancel();
        return;
      }
      if (_repository.retryIn <= Duration.zero) timer.cancel();
      setState(() {});
    });
  }

  void _edited(String field) {
    if (_fields.containsKey(field)) setState(() => _fields.remove(field));
  }

  Future<void> _submit() async {
    if (_sending ||
        _repository.retryIn > Duration.zero ||
        !_form.currentState!.validate()) {
      return;
    }
    FocusScope.of(context).unfocus();
    setState(() {
      _sending = true;
      _error = null;
    });
    final result = await _repository.submit(
        type: _type,
        subject: _subject.text,
        message: _message.text,
        contentType: widget.contentType,
        contentId: widget.contentId);
    if (!mounted) return;
    setState(() {
      _sending = false;
      _fields = Map.of(result.fields);
      if (result.submitted) {
        _reference = result.reference;
        _subject.clear();
        _message.clear();
      } else {
        _error = result.message;
      }
    });
    if (!result.submitted) {
      _form.currentState!.validate();
      _watchCooldown();
    }
  }

  @override
  void dispose() {
    _cooldown?.cancel();
    _subject.dispose();
    _message.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final waiting = _repository.retryIn > Duration.zero;
    return PopScope(
      canPop: !_sending,
      child: Scaffold(
        appBar: AppBar(title: Text(tr('feedback_title'))),
        body: SafeArea(
            child: SingleChildScrollView(
          padding: const EdgeInsets.all(20),
          child: Align(
            alignment: Alignment.topCenter,
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 600),
              child: _reference != null
                  ? Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        Icon(Icons.check_circle_outline_rounded,
                            size: 56, color: colors.primary),
                        const SizedBox(height: 20),
                        Semantics(
                            liveRegion: true,
                            child: Text(tr('feedback_success'),
                                style: Theme.of(context).textTheme.titleLarge,
                                textAlign: TextAlign.center)),
                        const SizedBox(height: 24),
                        Text(tr('feedback_reference')),
                        SelectableText(_reference!),
                        const SizedBox(height: 24),
                        FilledButton(
                            onPressed: () => Navigator.of(context).maybePop(),
                            child: Text(tr('feedback_done'))),
                      ],
                    )
                  : Form(
                      key: _form,
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Text(tr('feedback_intro'),
                              style: Theme.of(context).textTheme.bodyLarge),
                          const SizedBox(height: 20),
                          if (_error != null) ...[
                            Semantics(
                                liveRegion: true,
                                child: Text(_error!,
                                    key: const Key('feedback_error'),
                                    style: TextStyle(color: colors.error))),
                            const SizedBox(height: 16),
                          ],
                          DropdownButtonFormField<String>(
                            key: const Key('feedback_type'),
                            initialValue: _type,
                            isExpanded: true,
                            decoration: InputDecoration(
                                labelText: tr('feedback_type'),
                                border: const OutlineInputBorder(),
                                errorText: _fields['type']),
                            items: [
                              for (final type in FeedbackRepository.types)
                                DropdownMenuItem(
                                    value: type,
                                    child: Text(tr('feedback_type_$type')))
                            ],
                            onChanged: _sending
                                ? null
                                : (value) {
                                    _edited('type');
                                    setState(() => _type = value!);
                                  },
                          ),
                          const SizedBox(height: 20),
                          TextFormField(
                            key: const Key('feedback_subject'),
                            controller: _subject,
                            readOnly: _sending,
                            maxLength: 200,
                            textInputAction: TextInputAction.next,
                            decoration: InputDecoration(
                                labelText: tr('feedback_subject'),
                                border: const OutlineInputBorder()),
                            onChanged: (_) => _edited('subject'),
                            validator: (value) => (value ?? '').trim().isEmpty
                                ? tr('feedback_required')
                                : value!.trim().runes.length > 200
                                    ? tr('feedback_subject_limit')
                                    : _fields['subject'],
                          ),
                          const SizedBox(height: 12),
                          TextFormField(
                            key: const Key('feedback_message'),
                            controller: _message,
                            readOnly: _sending,
                            maxLength: 2000,
                            minLines: 6,
                            maxLines: 12,
                            textCapitalization: TextCapitalization.sentences,
                            decoration: InputDecoration(
                                labelText: tr('feedback_message'),
                                alignLabelWithHint: true,
                                border: const OutlineInputBorder()),
                            onChanged: (_) => _edited('message'),
                            validator: (value) => (value ?? '').trim().isEmpty
                                ? tr('feedback_required')
                                : value!.trim().runes.length > 2000
                                    ? tr('feedback_message_limit')
                                    : _fields['message'],
                          ),
                          const SizedBox(height: 12),
                          Text(tr('feedback_review_note'),
                              style: Theme.of(context).textTheme.bodySmall),
                          const SizedBox(height: 20),
                          if (waiting)
                            Padding(
                                padding: const EdgeInsets.only(bottom: 12),
                                child: Text(
                                    '${tr('feedback_retry_after')} ${(_repository.retryIn.inMilliseconds / 1000).ceil()}s')),
                          FilledButton(
                            key: const Key('feedback_submit'),
                            style: FilledButton.styleFrom(
                                minimumSize: const Size(48, 52)),
                            onPressed: _sending || waiting ? null : _submit,
                            child: _sending
                                ? const SizedBox(
                                    width: 22,
                                    height: 22,
                                    child: CircularProgressIndicator(
                                        strokeWidth: 2))
                                : Text(tr('feedback_submit')),
                          ),
                        ],
                      )),
            ),
          ),
        )),
      ),
    );
  }
}
