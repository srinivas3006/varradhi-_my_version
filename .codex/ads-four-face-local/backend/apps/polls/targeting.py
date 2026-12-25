"""One audience predicate for public listing, detail access and voting."""
from django.core.exceptions import ValidationError
from django.db.models import Q

from apps.accounts.location_profile_service import payload_from_user
from apps.locations.models import District, State, Subdistrict, Village


def request_location(request):
    user = getattr(request, 'user', None)
    if user and user.is_authenticated:
        return saved_location(user)
    from apps.notifications.devices import DeviceRegistrationService
    from apps.notifications.models import GuestDeviceSession
    device_id = (request.headers.get('X-Device-ID') or '').strip()
    secret = request.headers.get('X-Installation-Secret') or request.data.get('installation_secret', '')
    if not device_id or not secret:
        return None, None
    device = GuestDeviceSession.objects.filter(device_id=device_id, owner__isnull=True).first()
    if not device or not device.secret_hash:
        return None, None
    DeviceRegistrationService.verify(device, secret)
    return saved_location(device)


def saved_location(principal):
    try:
        canonical = payload_from_user(principal)
    except ValidationError:
        return None, None
    if canonical.most_specific_type:
        if any(not obj.is_active for obj in (canonical.state, canonical.district,
                                             canonical.subdistrict, canonical.village) if obj):
            return None, None
        return canonical.state, canonical.district, canonical.subdistrict, canonical.village
    # Legacy text must resolve unambiguously; never infer a district from city.
    states = list(State.objects.filter(is_active=True,
        name_en__iexact=(getattr(principal, 'location_state', '') or '').strip())[:2])
    if len(states) != 1:
        return None, None
    districts = list(District.objects.filter(is_active=True, state=states[0],
        name_en__iexact=(getattr(principal, 'location_district', '') or '').strip())[:2])
    district = districts[0] if len(districts) == 1 else None
    mandals = list(Subdistrict.objects.filter(is_active=True, district=district,
        name_en__iexact=(getattr(principal, 'location_subdistrict', '') or '').strip())[:2]) if district else []
    mandal = mandals[0] if len(mandals) == 1 else None
    villages = list(Village.objects.filter(is_active=True, subdistrict=mandal,
        name_en__iexact=(getattr(principal, 'location_village', '') or '').strip())[:2]) if mandal else []
    return states[0], district, mandal, villages[0] if len(villages) == 1 else None


def audience_q(location):
    from .models import PollRegion
    state, district, mandal, village = (*location, None, None)[:4]
    match = Q(coverage_level='global')
    if state:
        match |= Q(coverage_level='state', state=state, state__is_active=True)
    if district and state:
        match |= Q(coverage_level='district', state=state, district=district,
                   state__is_active=True, district__is_active=True)
        if mandal:
            match |= Q(coverage_level='mandal', state=state, district=district,
                       subdistrict=mandal, state__is_active=True, district__is_active=True,
                       subdistrict__is_active=True)
        if village and mandal:
            match |= Q(coverage_level='village', state=state, district=district,
                       subdistrict=mandal, village=village, state__is_active=True,
                       district__is_active=True, subdistrict__is_active=True, village__is_active=True)
            # Boundary overlaps are ambiguous: never grant multiple regions of one kind.
            regions = list(PollRegion.objects.filter(state=state, is_active=True,
                                                     villages=village).values_list('kind', 'pk'))
            for kind in ('municipality', 'assembly'):
                ids = [pk for region_kind, pk in regions if region_kind == kind]
                if len(ids) == 1:
                    match |= Q(coverage_level=kind, state=state, region_id=ids[0],
                               state__is_active=True, region__is_active=True)
    return match
