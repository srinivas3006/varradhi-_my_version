from django.db.models import Q

from apps.locations.models import District, LocationAlias, State, Subdistrict, Village, normalize_location_text


def active_states():
    return State.objects.filter(is_active=True).order_by('sort_order', 'name_en')


def active_districts(*, state: str = '', state_id: str = ''):
    queryset = District.objects.filter(is_active=True, state__is_active=True).select_related('state')
    if state_id:
        queryset = queryset.filter(state_id=state_id)
    elif state:
        queryset = queryset.filter(Q(state__slug=state) | Q(state__name_en__iexact=state) | Q(state__code__iexact=state))
    return queryset.order_by('state__sort_order', 'sort_order', 'name_en')


def active_subdistricts(*, state: str = '', district: str = '', district_id: str = ''):
    queryset = Subdistrict.objects.filter(
        is_active=True,
        district__is_active=True,
        district__state__is_active=True,
    ).select_related('district', 'district__state')
    if district_id:
        queryset = queryset.filter(district_id=district_id)
    elif district:
        queryset = queryset.filter(Q(district__slug=district) | Q(district__name_en__iexact=district) | Q(district__code__iexact=district))
    if state:
        queryset = queryset.filter(Q(district__state__slug=state) | Q(district__state__name_en__iexact=state) | Q(district__state__code__iexact=state))
    return queryset.order_by('district__state__sort_order', 'district__sort_order', 'sort_order', 'name_en')


def active_villages(*, state: str = '', district: str = '', subdistrict: str = '', subdistrict_id: str = '', pincode: str = ''):
    queryset = Village.objects.filter(
        is_active=True,
        subdistrict__is_active=True,
        subdistrict__district__is_active=True,
        subdistrict__district__state__is_active=True,
    ).select_related('subdistrict', 'subdistrict__district', 'subdistrict__district__state')
    if subdistrict_id:
        queryset = queryset.filter(subdistrict_id=subdistrict_id)
    elif subdistrict:
        queryset = queryset.filter(Q(subdistrict__slug=subdistrict) | Q(subdistrict__name_en__iexact=subdistrict) | Q(subdistrict__code__iexact=subdistrict))
    if district:
        queryset = queryset.filter(Q(subdistrict__district__slug=district) | Q(subdistrict__district__name_en__iexact=district) | Q(subdistrict__district__code__iexact=district))
    if state:
        queryset = queryset.filter(Q(subdistrict__district__state__slug=state) | Q(subdistrict__district__state__name_en__iexact=state) | Q(subdistrict__district__state__code__iexact=state))
    if pincode:
        queryset = queryset.filter(pincode=pincode)
    return queryset.order_by('subdistrict__district__state__sort_order', 'subdistrict__district__sort_order', 'subdistrict__sort_order', 'sort_order', 'name_en')


def search_locations(query: str, *, limit: int = 20):
    normalized = normalize_location_text(query)
    if not normalized:
        return []
    limit = max(1, min(int(limit or 20), 50))
    text_q = Q(name_en__icontains=query) | Q(name_te__icontains=query) | Q(slug__icontains=normalized.replace(' ', '-'))

    states = list(active_states().filter(text_q)[:limit])
    remaining = max(0, limit - len(states))
    districts = list(active_districts().filter(Q(name_en__icontains=query) | Q(name_te__icontains=query) | Q(slug__icontains=normalized.replace(' ', '-')))[:remaining])
    remaining = max(0, limit - len(states) - len(districts))
    subdistricts = list(active_subdistricts().filter(Q(name_en__icontains=query) | Q(name_te__icontains=query) | Q(slug__icontains=normalized.replace(' ', '-')))[:remaining])
    remaining = max(0, limit - len(states) - len(districts) - len(subdistricts))
    villages = list(active_villages().filter(Q(name_en__icontains=query) | Q(name_te__icontains=query) | Q(slug__icontains=normalized.replace(' ', '-')) | Q(pincode=query))[:remaining])
    remaining = max(0, limit - len(states) - len(districts) - len(subdistricts) - len(villages))
    alias_results = []
    if remaining:
        aliases = (
            LocationAlias.objects.filter(is_active=True, normalized_alias__icontains=normalized)
            .select_related('state', 'district', 'subdistrict', 'village')
            .order_by('normalized_alias')[:remaining]
        )
        seen = (
            {('state', item.id) for item in states}
            | {('district', item.id) for item in districts}
            | {('subdistrict', item.id) for item in subdistricts}
            | {('village', item.id) for item in villages}
        )
        for alias in aliases:
            if alias.state_id and ('state', alias.state_id) not in seen:
                alias_results.append(('state', alias.state))
                seen.add(('state', alias.state_id))
            elif alias.district_id and ('district', alias.district_id) not in seen:
                alias_results.append(('district', alias.district))
                seen.add(('district', alias.district_id))
            elif alias.subdistrict_id and ('subdistrict', alias.subdistrict_id) not in seen:
                alias_results.append(('subdistrict', alias.subdistrict))
                seen.add(('subdistrict', alias.subdistrict_id))
            elif alias.village_id and ('village', alias.village_id) not in seen:
                alias_results.append(('village', alias.village))
                seen.add(('village', alias.village_id))

    return [
        *[('state', item) for item in states],
        *[('district', item) for item in districts],
        *[('subdistrict', item) for item in subdistricts],
        *[('village', item) for item in villages],
        *alias_results,
    ]
