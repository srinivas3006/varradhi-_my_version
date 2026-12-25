import 'location_model.dart';

/// A device or account choice, scoped independently of the active feed.
class NewsHome {
  static const levels = ['state', 'district', 'subdistrict', 'village'];
  final Map<String, dynamic> fields;
  const NewsHome([this.fields = const {}]);

  String value(String key) => fields[key]?.toString().trim() ?? '';
  String get level => levels.reversed.firstWhere(
      (k) => value(k).isNotEmpty || value('${k}_id').isNotEmpty,
      orElse: () => '');
  String get id => value('${level}_id');
  String get label =>
      levels.reversed.map(value).where((s) => s.isNotEmpty).toSet().join(', ');
  bool get empty => level.isEmpty;
  bool get confirmed => fields['confirmed'] == true && id.isNotEmpty;
  bool get pending => fields['pending'] == true;
  String get identity => id.isEmpty ? '$level:$label' : '$level:$id';
  bool same(NewsHome other) => identity == other.identity;

  Map<String, dynamic> get confirmation => {
        if (confirmed && ['manual', 'gps'].contains(value('source'))) ...{
          'location_source': value('source'),
          'location_confirmed': true,
          if (value('at').isNotEmpty) 'location_confirmed_at': value('at'),
        }
      };

  factory NewsHome.fromProfile(Map<String, dynamic> data) {
    final p = LocationProfile.fromJson(data);
    final names = [
      p.stateName,
      p.districtName,
      p.subdistrictName,
      p.villageName
    ];
    final nodes = [p.state, p.district, p.subdistrict, p.village];
    final scope = levels.indexOf(p.locationType);
    return NewsHome({
      for (int i = 0; i < levels.length && (scope < 0 || i <= scope); i++) ...{
        levels[i]: names[i],
        '${levels[i]}_id': nodes[i]?.id ?? (scope == i ? p.locationId : null)
      },
      'confirmed': data['location_confirmed'] == true &&
          (data['location_status'] == null ||
              data['location_status'] == 'confirmed') &&
          data['location_confirmation_required'] != true,
      'source': data['location_source'],
      'at': data['location_confirmed_at']
    });
  }
}

bool matchesGuestConfirmation(int? status, Map request, Map response) {
  if (status != 201 ||
      response['location_confirmed'] != true ||
      response['location_confirmation_required'] == true) {
    return false;
  }
  final deepest = NewsHome.levels.lastIndexWhere(
      (key) => (request['${key}_id']?.toString() ?? '').isNotEmpty);
  if (deepest < 0) return false;
  for (final (index, key) in NewsHome.levels.indexed) {
    final id = request['${key}_id'];
    final actual = response['canonical_$key'];
    if (id != null && id != actual) return false;
    if (index > deepest && actual != null) return false;
  }
  return true;
}
