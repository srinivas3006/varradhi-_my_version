"""Apply the scoped creator-form presentation change to its saved baseline."""
from pathlib import Path

path = Path('lib/screens/create_post_screen.dart')
source = path.read_text(encoding='utf-8')
assert 'creator_form_ui.dart' not in source, 'Already redesigned; do not apply twice.'


def swap(old, new):
    global source
    assert source.count(old) == 1, old[:90]
    source = source.replace(old, new, 1)


def close_paren(text, start):
    depth, quote, escaped = 0, None, False
    for i in range(start, len(text)):
        c = text[i]
        if quote:
            if escaped: escaped = False
            elif c == '\\': escaped = True
            elif c == quote: quote = None
        elif c in "'\"": quote = c
        elif c == '(': depth += 1
        elif c == ')':
            depth -= 1
            if not depth: return i
    raise ValueError('Unclosed call')


swap("import '../widgets/ugc_location_sheet.dart';", "import '../widgets/ugc_location_sheet.dart';\nimport '../widgets/ugc/creator_form_ui.dart';")
start = source.index('  Widget _buildUploadForm()')
end = source.index('  /// Button text for each step', start)
form = source[start:end]
form = form.replace('backgroundColor: Theme.of(context).scaffoldBackgroundColor,',
    'backgroundColor: isDark ? Theme.of(context).scaffoldBackgroundColor : const Color(0xFFF5F6F8),', 1)
title_start = form.index('        title: const Column(')
title_end = form.index('        // As a tab', title_start)
form = form[:title_start] + """        title: const Text('వార్తను పోస్ట్ చేయండి',
          style: TextStyle(fontSize: 19, fontWeight: FontWeight.w800)),
""" + form[title_end:]
form = form.replace('padding: const EdgeInsets.all(20),\n          child: Column(',
    """keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
          padding: const EdgeInsets.fromLTRB(16, 16, 16, 24),
          child: Center(child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 680),
            child: Column(""", 1)
form = form.replace('            children: [\n              // Missing Local Files Warning', """            children: [
              Padding(padding: const EdgeInsets.fromLTRB(4, 0, 4, 20),
                child: Text('మీ ప్రాంతంలో జరుగుతున్న విశేషాలను పంచుకోండి',
                  style: TextStyle(fontSize: 14, height: 1.6,
                    color: Theme.of(context).colorScheme.onSurfaceVariant))),
              // Missing Local Files Warning""", 1)
type_start = form.index("              const Text('వార్తా రకం',")
type_end = form.index('              Row(', type_start)
form = form[:type_start] + """              CreatorSection(number: '01', title: 'వార్తా రకం & మీడియా',
                subtitle: 'మీ వార్తకు ఫోటోలు లేదా వీడియోలు జోడించండి', children: [
""" + form[type_end:]
form = form.replace("icon: '🖼️'", 'icon: Icons.photo_library_outlined', 1)
form = form.replace("icon: '🎥'", 'icon: Icons.videocam_outlined', 1)
form = form.replace('height: 150,', 'height: hasMedia ? 176 : null,', 1)
form = form.replace('const Color(0xFFFBFBFC)', 'Theme.of(context).colorScheme.surfaceContainerLow', 1)
form = form.replace('style: hasMedia ? BorderStyle.solid : BorderStyle.none,', 'style: BorderStyle.solid,', 1)
prompt_start = form.index('                      : Column(', form.index('// Upload Box'))
prompt_end = close_paren(form, form.index('(', prompt_start))
form = form[:prompt_start] + '                      : CreatorUploadPrompt(isImage: _controller.type == PostType.image)' + form[prompt_end + 1:]
loc_start = form.index('              const SizedBox(height: 14),\n              // Story location:')
loc_end = form.index("              const Text('శీర్షిక',", loc_start)
form = form[:loc_start] + """              ]),
              CreatorSection(number: '02', title: 'సంఘటన ప్రాంతం',
                subtitle: 'వార్త జరిగిన ప్రాంతాన్ని నిర్ధారించండి',
                children: [_buildLocationCard(isDark)]),
              CreatorSection(number: '03', title: 'వార్త వివరాలు',
                subtitle: 'శీర్షిక, వర్గం మరియు పూర్తి వివరాలు', children: [
""" + form[loc_end:]
for hint in ['ఉదా: సూర్యాపేట రోడ్డు మరమ్మతుల సమాచారం', 'వార్తకు సంబంధించిన పూర్తి వివరాలను రాయండి...']:
    hint_at = form.index("hintText: '" + hint + "'")
    deco_at = form.rfind('InputDecoration(', 0, hint_at)
    deco_end = close_paren(form, form.index('(', deco_at))
    form = form[:deco_at] + "creatorInputDecoration(context, '" + hint + "')" + form[deco_end + 1:]
form = form.replace('controller: _titleController,', "controller: _titleController,\n                scrollPadding: const EdgeInsets.all(80),", 1)
form = form.replace('controller: _captionController,', "controller: _captionController,\n                scrollPadding: const EdgeInsets.all(80),", 1)
# Topic callbacks/keys remain unchanged; only their affordance becomes native Material.
form = form.replace('return GestureDetector(\n                      key: Key(\'ugc_category_${cat.slug}\'),',
    "return Semantics(selected: selected, button: true, child: InkWell(\n                      borderRadius: BorderRadius.circular(16),\n                      key: Key('ugc_category_${cat.slug}'),", 1)
form = form.replace('horizontal: 14, vertical: 8),', 'horizontal: 14, vertical: 12),', 1)
form = form.replace('child: Container(\n                        padding:', 'child: Container(\n                        constraints: const BoxConstraints(minHeight: 48),\n                        padding:', 1)
form = form.replace('borderRadius: BorderRadius.circular(20),\n                          border: Border.all(',
    'borderRadius: BorderRadius.circular(16),\n                          border: Border.all(', 1)
cat_end = form.index('                  }).toList(),')
last_close = form.rfind('                    );', 0, cat_end)
form = form[:last_close] + form[last_close:].replace('                    );', '                    ));', 1)
form = form.replace('fontSize: 11.5,', 'fontSize: 13, height: 1.5,', 1)
language_start = form.index('              // News language:')
form = form[:language_start] + """              ]),
              CreatorSection(number: '04', title: 'భాష & సమర్పణ',
                subtitle: 'వివరాలు చూసి సమీక్ష కోసం పంపండి', children: [
""" + form[language_start:]
language_row = form.index('              Row(', form.index('// News language:'))
language_end = close_paren(form, form.index('(', language_row))
form = form[:language_row] + """              const Text('వార్త భాష', style: TextStyle(fontSize: 13, fontWeight: FontWeight.w700)),
              const SizedBox(height: 12),
              Wrap(spacing: 12, runSpacing: 12, children: [
                for (final (code, label) in const [('te', 'తెలుగు'), ('en', 'English')])
                  SizedBox(width: 112, child: CreatorOption(
                    key: Key('ugc_language_$code'), label: label,
                    selected: _controller.language == code,
                    onTap: _controller.isSubmittingOrUploading ? null : () => _controller.setLanguage(code))),
              ])""" + form[language_end + 1:]
form = form.replace("                          Text(\n                            _controller.status", "                          Expanded(child: Text(\n                            _controller.status", 1)
form = form.replace('color: AppColors.primary),\n                          ),\n                          if (_controller.status',
    'color: AppColors.primary),\n                          )),\n                          if (_controller.status', 1)
form = form.replace("                            GestureDetector(\n                              onTap: _controller.cancelUpload,\n                              child: const Text('రద్దు చేయి',",
    "                            TextButton(\n                              onPressed: _controller.cancelUpload,\n                              child: const Text('రద్దు చేయి',", 1)
form = form.replace('height: 52,\n                child: ElevatedButton(',
    'child: ElevatedButton(\n                  key: const Key(\'ugc_submit_button\'),', 1)
form = form.replace('backgroundColor: AppColors.primary,\n                    foregroundColor: Colors.white,',
    'backgroundColor: creatorAccent,\n                    foregroundColor: Colors.white,\n                    minimumSize: const Size.fromHeight(56),\n                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 16),', 1)
form = form.replace('elevation: 8,', 'elevation: 2,', 1)
form = form.replace('overflow: TextOverflow.ellipsis,\n                          style: const TextStyle(',
    'textAlign: TextAlign.center,\n                          style: const TextStyle(', 1)
form = form.replace('const SizedBox(height: 40),\n            ],\n          ),',
    'const SizedBox(height: 4),\n              ]),\n            ],\n          ))),', 1)
source = source[:start] + form + source[end:]
# Typography/colors of existing selected states only.
source = source.replace('color: selected\n                              ? AppColors.primary', 'color: selected\n                              ? creatorAccent', 1)
# Replace only the private post-type view, retaining its supplied action.
start = source.index('  Widget _typeCard({')
end = source.index('  @override\n  void dispose()', start)
source = source[:start] + """  Widget _typeCard({
    required IconData icon,
    required String label,
    required bool selected,
    required VoidCallback onTap,
  }) => CreatorOption(icon: icon, label: label, selected: selected, onTap: onTap);

""" + source[end:]
path.write_text(source, encoding='utf-8')
print('Applied scoped form presentation refactor.')
