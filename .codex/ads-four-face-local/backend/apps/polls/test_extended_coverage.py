import pytest
from rest_framework.test import APIClient

from apps.locations.models import State, District, Subdistrict, Village
from apps.polls.models import Poll, PollRegion
from apps.polls.serializers import PollCreateSerializer
from apps.polls.test_targeting import admin_client, client_for, make_poll, tree, user  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def locality(tree, user):
    mandal = Subdistrict.objects.create(district=tree[1], name_en='Tandur', slug='tandur')
    village = Village.objects.create(subdistrict=mandal, name_en='Locality', slug='locality')
    user.canonical_district = None
    user.canonical_village = village
    user.save()
    return mandal, village


def payload(tree, locality, level):
    result = {'question': 'Local priorities?', 'options': ['Water', 'Roads'],
        'coverage_level': level, 'state_id': str(tree[0].pk)}
    if level in {'mandal', 'village'}:
        result.update(district_id=str(tree[1].pk), subdistrict_id=str(locality[0].pk))
    if level == 'village':
        result['village_id'] = str(locality[1].pk)
    return result


def region(tree, locality, kind='assembly', name='Reviewed area'):
    area = PollRegion.objects.create(name=name, kind=kind, state=tree[0], source='Reviewed boundary revision 1')
    area.villages.add(locality[1])
    return area


@pytest.mark.parametrize('level', ['mandal', 'village', 'municipality', 'assembly'])
def test_new_coverage_list_detail_vote_and_search(tree, locality, user, admin_client, level):
    data = payload(tree, locality, level)
    if level in {'municipality', 'assembly'}:
        data['region_id'] = str(region(tree, locality, level).pk)
    response = admin_client.post('/admin/api/polls/', data, format='json')
    assert response.status_code == 201, response.content
    poll_id = response.json()['data']['id']
    client = client_for(user)
    assert poll_id in {p['id'] for p in client.get('/api/v1/polls/').json()['data']}
    assert client.get(f'/api/v1/polls/{poll_id}/').status_code == 200
    search = client.get('/api/v1/search/', {'q': 'priorities'})
    assert poll_id in {p['id'] for p in search.json()['data']['sections']['polls']}
    assert client.post(f'/api/v1/polls/{poll_id}/vote/', {'choice': 'a'}, format='json').status_code == 200
    for change in ({'coverage_level': 'global'}, {'subdistrict_id': None} if level == 'mandal'
                   else {'village_id': None} if level == 'village' else {'region_id': None}):
        assert admin_client.patch(f'/admin/api/polls/{poll_id}/', change, format='json').status_code == 400
    assert APIClient().get(f'/api/v1/polls/{poll_id}/').status_code == 404
    assert APIClient().post(f'/api/v1/polls/{poll_id}/vote/', data | {'choice': 'a'}, format='json').status_code == 403
    assert APIClient().get(f'/poll/{poll_id}/').status_code == 404


def test_village_cannot_see_neighbouring_village_or_mandal(tree, locality, user):
    other = Subdistrict.objects.create(district=tree[1], name_en='Other', slug='other')
    neighbour = Village.objects.create(subdistrict=locality[0], name_en='Neighbour', slug='neighbour')
    for level, mandal, village in [('mandal', other, None), ('village', locality[0], neighbour)]:
        poll = make_poll(coverage_level=level, state=tree[0], district=tree[1], subdistrict=mandal, village=village)
        client = client_for(user)
        assert client.get(f'/api/v1/polls/{poll.pk}/').status_code == 404
        assert client.post(f'/api/v1/polls/{poll.pk}/vote/', {'choice': 'a'}, format='json').status_code == 403


def test_mandal_reader_gets_mandal_but_not_village_or_mapped_region(tree, locality, user):
    user.canonical_village, user.canonical_subdistrict = None, locality[0]
    user.save()
    polls = [make_poll(coverage_level='mandal', state=tree[0], district=tree[1], subdistrict=locality[0]),
        make_poll(coverage_level='village', state=tree[0], district=tree[1], subdistrict=locality[0], village=locality[1]),
        make_poll(coverage_level='assembly', state=tree[0], region=region(tree, locality))]
    assert [p['id'] for p in client_for(user).get('/api/v1/polls/').json()['data']] == [str(polls[0].pk)]


def test_wrong_hierarchy_and_empty_boundary_rejected(tree, locality, admin_client):
    wrong = Subdistrict.objects.create(district=tree[2], name_en='Wrong', slug='wrong')
    data = payload(tree, locality, 'village') | {'subdistrict_id': str(wrong.pk)}
    assert admin_client.post('/admin/api/polls/', data, format='json').status_code == 400
    area = PollRegion.objects.create(name='Unmapped', state=tree[0], kind='assembly', source='Pending review')
    for kind in ('assembly', 'municipality'):
        data = payload(tree, locality, kind) | {'region_id': str(area.pk)}
        assert admin_client.post('/admin/api/polls/', data, format='json').status_code == 400


def test_regions_admin_create_filter_validation_and_freeze(tree, locality, admin_client):
    data = {'name': 'Assembly 1', 'kind': 'assembly', 'state_id': str(tree[0].pk),
            'village_ids': [str(locality[1].pk)], 'source': 'Reviewed official boundary revision'}
    assert APIClient().post('/admin/api/polls/regions/', data, format='json').status_code in (401, 403)
    response = admin_client.post('/admin/api/polls/regions/', data, format='json')
    assert response.status_code == 201, response.content
    area_id = response.json()['data']['id']
    assert admin_client.get('/admin/api/polls/regions/', {'kind': 'assembly'}).json()['data'][0]['id'] == area_id
    assert admin_client.get('/admin/api/polls/regions/', {'state_id': 'invalid'}).status_code == 400
    make_poll(coverage_level='assembly', state=tree[0], region_id=area_id)
    for change in ({'village_ids': []}, {'name': 'Changed'}, {'state_id': str(tree[0].pk), 'source': 'Changed'}):
        assert admin_client.patch(f'/admin/api/polls/regions/{area_id}/', change, format='json').status_code == 400
    assert admin_client.patch(f'/admin/api/polls/regions/{area_id}/', {'is_active': False}, format='json').status_code == 200
    # Same village can belong to one municipality AND one Assembly, but not two active Assemblies.
    data['name'] = 'Assembly 2'
    assert admin_client.post('/admin/api/polls/regions/', data, format='json').status_code == 201
    data['name'] = 'Assembly 3'
    assert admin_client.post('/admin/api/polls/regions/', data, format='json').status_code == 400
    data.update(kind='municipality', name='Town 1')
    assert admin_client.post('/admin/api/polls/regions/', data, format='json').status_code == 201


def test_inactive_or_ambiguous_boundary_fails_closed(tree, locality, user):
    area = region(tree, locality)
    poll = make_poll(coverage_level='assembly', state=tree[0], region=area)
    client = client_for(user)
    assert client.get(f'/api/v1/polls/{poll.pk}/').status_code == 200
    conflict = region(tree, locality, name='Conflicting imported boundary')
    assert client.get(f'/api/v1/polls/{poll.pk}/').status_code == 404
    conflict.is_active = False
    conflict.save()
    assert client.get(f'/api/v1/polls/{poll.pk}/').status_code == 200
    area.is_active = False
    area.save()
    assert client.get(f'/api/v1/polls/{poll.pk}/').status_code == 404


def test_legacy_guest_full_locality_uses_verified_mapping(tree, locality):
    from apps.notifications.services import NotificationService
    area = region(tree, locality, 'municipality')
    poll = make_poll(coverage_level='municipality', state=tree[0], region=area)
    device = NotificationService.register_guest_device({'device_id': 'extended-poll-guest',
        'fcm_token': 'valid_extended_poll_token_abcdefghijklmnopqrstuvwxyz', 'state': tree[0].name_en,
        'district': tree[1].name_en, 'subdistrict': locality[0].name_en, 'village': locality[1].name_en})
    headers = {'HTTP_X_DEVICE_ID': device.device_id, 'HTTP_X_INSTALLATION_SECRET': device.registration_secret}
    assert APIClient().get(f'/api/v1/polls/{poll.pk}/', **headers).status_code == 200


def test_database_rejects_inapplicable_fields(tree, locality):
    from django.db import IntegrityError, transaction
    with pytest.raises(IntegrityError), transaction.atomic():
        make_poll(coverage_level='global', village=locality[1])


def test_switch_coverage_clears_stale_fields_before_voting(tree, locality, admin_client):
    response = admin_client.post('/admin/api/polls/', payload(tree, locality, 'village'), format='json')
    poll_id = response.json()['data']['id']
    response = admin_client.patch(f'/admin/api/polls/{poll_id}/', {'coverage_level': 'global'}, format='json')
    assert response.status_code == 200, response.content
    assert all(response.json()['data'][field] is None for field in
               ('state_id', 'district_id', 'subdistrict_id', 'village_id', 'region_id'))


def test_region_cross_state_and_inactive_locality_rejected(tree, locality, admin_client):
    state = State.objects.create(name_en='Other', slug='other', code='OT')
    data = {'name': 'Wrong', 'kind': 'assembly', 'state_id': str(state.pk),
            'village_ids': [str(locality[1].pk)], 'source': 'Reviewed boundary'}
    assert admin_client.post('/admin/api/polls/regions/', data, format='json').status_code == 400
    locality[0].is_active = False
    locality[0].save()
    data['state_id'] = str(tree[0].pk)
    assert admin_client.post('/admin/api/polls/regions/', data, format='json').status_code == 400


def test_stale_region_edit_revalidated_after_poll_created(tree, locality):
    from rest_framework.exceptions import ValidationError
    from apps.polls.serializers import PollRegionSerializer
    area = region(tree, locality)
    edit = PollRegionSerializer(area, data={'name': 'Stale edit'}, partial=True)
    assert edit.is_valid(), edit.errors
    make_poll(coverage_level='assembly', state=tree[0], region=area)
    with pytest.raises(ValidationError):
        edit.save()


def test_stale_poll_create_revalidates_deactivated_region(tree, locality):
    from rest_framework.exceptions import ValidationError
    area = region(tree, locality)
    create = PollCreateSerializer(data=payload(tree, locality, 'assembly') | {'region_id': str(area.pk)})
    assert create.is_valid(), create.errors
    PollRegion.objects.filter(pk=area.pk).update(is_active=False)
    with pytest.raises(ValidationError):
        create.save()
