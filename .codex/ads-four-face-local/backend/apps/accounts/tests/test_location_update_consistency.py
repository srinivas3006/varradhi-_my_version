from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from django.core.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts.location_profile_service import (
    UserLocationPayload, apply_home_location, canonical_payload_from_ids,
)
from apps.accounts.serializers import AdminUserUpdateSerializer
from apps.locations.models import District, State, Subdistrict, Village
from apps.notifications.models import GuestDeviceSession
from apps.notifications.publication import PublicationNotificationService
from apps.notifications.services import NotificationService

pytestmark = pytest.mark.django_db


@pytest.fixture
def tree():
    state = State.objects.create(name_en='Telangana', slug='consistency-ts', code='CTS')
    district = District.objects.create(state=state, name_en='Suryapet', slug='consistency-surya')
    other = District.objects.create(state=state, name_en='Mancherial', slug='consistency-manch')
    mandal = Subdistrict.objects.create(district=district, name_en='Mothey', slug='consistency-mothey')
    village = Village.objects.create(subdistrict=mandal, name_en='Kesaram', slug='consistency-kesaram')
    return state, district, other, mandal, village


@pytest.fixture
def user(django_user_model):
    return django_user_model.objects.create_user(email='location-consistency@example.com', password='test-pass')


def register(**data):
    return NotificationService.register_guest_device({
        'device_id': str(uuid4()), 'fcm_token': 'location_token_' + uuid4().hex, **data,
    })


def update(device, **data):
    NotificationService.register_guest_device({
        'device_id': device.device_id, 'fcm_token': device.fcm_token,
        'installation_secret': device.registration_secret, **data,
    })
    device.refresh_from_db()


def test_guest_text_move_clears_canonical_and_matches_new_district(tree):
    state, district, other, _, _ = tree
    device = register(district_id=str(district.pk))
    update(device, state=state.name_en, district=other.name_en)
    assert device.canonical_district_id is None
    content = SimpleNamespace(
        coverage_level='district', media_metadata={}, state=state.name_en,
        district=other.name_en, subdistrict='', village='', city='',
        canonical_state=state, canonical_district=other,
        canonical_subdistrict_id=None, canonical_village_id=None,
    )
    assert GuestDeviceSession.objects.filter(pk=device.pk).filter(
        PublicationNotificationService.audience_q(content),
    ).exists()


def test_guest_ids_replace_text_and_clear_children(tree):
    state, _, other, _, village = tree
    device = register(village_id=str(village.pk))
    update(device, district_id=str(other.pk))
    assert device.canonical_district_id == other.pk
    assert device.canonical_village_id is None
    assert device.location_state == state.name_en
    assert device.location_district == other.name_en
    assert device.location_subdistrict is None
    assert device.location_village is None


@pytest.mark.parametrize('clear', [dict(state=None, district=None), dict(district_id=None)])
def test_guest_explicit_clear_removes_old_hierarchy(tree, clear):
    device = register(village_id=str(tree[-1].pk))
    update(device, **clear)
    assert device.canonical_village_id is None
    assert device.location_district is None
    assert device.location_village is None


def test_guest_token_refresh_preserves_location_and_preferences(tree):
    device = register(village_id=str(tree[-1].pk), preferences={'enabled': False})
    update(device)
    assert device.canonical_village_id == tree[-1].pk
    assert device.location_village == tree[-1].name_en
    assert device.preferences == {'enabled': False}


def test_guest_same_text_preserves_canonical_hierarchy(tree):
    state, district, _, _, village = tree
    device = register(village_id=str(village.pk))
    update(device, state=state.name_en, district=district.name_en)
    assert device.canonical_village_id == village.pk
    assert device.location_village == village.name_en


def test_guest_text_only_move_clears_omitted_children(tree):
    state, district, other, mandal, village = tree
    device = register(state=state.name_en, district=district.name_en,
                      subdistrict=mandal.name_en, village=village.name_en)
    update(device, district=other.name_en)
    assert device.location_state == state.name_en
    assert device.location_district == other.name_en
    assert device.location_subdistrict is None
    assert device.location_village is None


def test_canonical_profile_never_invents_city(tree, user):
    state, district, _, _, _ = tree
    user.location_city = 'Old City'
    apply_home_location(user, UserLocationPayload(state=state, district=district))
    assert user.location_city is None
    apply_home_location(user, UserLocationPayload(state=state))
    assert user.location_city is None


@pytest.mark.parametrize('children', [{}, {'subdistrict': '', 'village': ''}])
def test_legacy_unresolved_move_clears_old_hierarchy(tree, user, children):
    state, district, other, mandal, village = tree
    apply_home_location(user, UserLocationPayload(state, district, mandal, village))
    client = APIClient()
    client.force_authenticate(user)
    with patch('apps.locations.services.location_resolver_service.LocationResolverService.resolve_legacy',
               return_value=SimpleNamespace(resolved=False, confidence=0)):
        response = client.post('/api/v1/user/location/', {
            'state': state.name_en, 'district': other.name_en, **children,
        }, format='json')
    assert response.status_code == 200, response.content
    user.refresh_from_db()
    assert user.location_district == other.name_en
    assert user.location_subdistrict is None
    assert user.location_village is None
    assert user.canonical_village_id is None


def test_admin_text_edit_clears_canonical_and_children(tree, user):
    state, district, other, mandal, village = tree
    apply_home_location(user, UserLocationPayload(state, district, mandal, village))
    serializer = AdminUserUpdateSerializer(user, data={'location_district': other.name_en}, partial=True)
    assert serializer.is_valid(), serializer.errors
    serializer.save()
    user.refresh_from_db()
    assert user.canonical_village_id is None
    assert user.location_village is None
    assert user.location_district == other.name_en


def test_admin_invalid_hierarchy_does_not_partially_save(tree, user):
    serializer = AdminUserUpdateSerializer(user, data={
        'full_name': 'Must not persist', 'canonical_district': str(tree[2].pk),
        'canonical_village': str(tree[-1].pk),
    }, partial=True)
    assert serializer.is_valid(), serializer.errors
    with pytest.raises(ValidationError):
        serializer.save()
    user.refresh_from_db()
    assert user.full_name != 'Must not persist'


def test_admin_late_failure_rolls_back_other_edits(tree, user):
    original_name = user.full_name
    serializer = AdminUserUpdateSerializer(user, data={
        'full_name': 'Must not persist', 'canonical_district': str(tree[1].pk),
    }, partial=True)
    assert serializer.is_valid(), serializer.errors
    with patch('apps.accounts.location_profile_service.apply_home_location', side_effect=RuntimeError('failed')):
        with pytest.raises(RuntimeError):
            serializer.save()
    user.refresh_from_db()
    assert user.full_name == original_name


@pytest.mark.parametrize('parent_index', [0, 1, 3])
def test_canonical_write_rejects_inactive_ancestor(tree, parent_index):
    parent = tree[parent_index]
    parent.is_active = False
    parent.save(update_fields=['is_active'])
    with pytest.raises(ValidationError):
        canonical_payload_from_ids({'village_id': str(tree[-1].pk)})
