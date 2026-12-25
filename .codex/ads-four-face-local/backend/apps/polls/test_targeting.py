from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.locations.models import State, District, Subdistrict, Village
from apps.notifications.services import NotificationService
from apps.polls.models import Poll, PollOption, UserVote
from apps.polls.serializers import PollCreateSerializer

pytestmark = pytest.mark.django_db


@pytest.fixture
def tree():
    state = State.objects.create(name_en='Telangana', slug='telangana', code='TS')
    district = District.objects.create(state=state, name_en='Vikarabad', slug='vikarabad')
    other = District.objects.create(state=state, name_en='Mancherial', slug='mancherial')
    return state, district, other


@pytest.fixture
def user(django_user_model, tree):
    return django_user_model.objects.create_user(email='poll-local@example.com', password='password',
                                                 canonical_district=tree[1])


@pytest.fixture
def admin_client(django_user_model):
    client = APIClient()
    client.force_authenticate(django_user_model.objects.create_user(
        email='poll-manager@example.com', password='password', is_admin=True))
    return client


def make_poll(**attrs):
    return Poll.objects.create(question='Which improvement?', option_a='Roads', option_b='Water', **attrs)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def test_list_filters_saved_location_before_pagination(tree, user):
    state, district, other = tree
    global_poll = make_poll()
    state_poll = make_poll(coverage_level='state', state=state)
    local_poll = make_poll(coverage_level='district', state=state, district=district)
    for _ in range(22):
        make_poll(coverage_level='district', state=state, district=other)
    response = client_for(user).get('/api/v1/polls/')
    assert response.status_code == 200, response.content
    assert {p['id'] for p in response.json()['data']} == {str(p.pk) for p in (global_poll, state_poll, local_poll)}
    assert 'next' in response.json()['meta']
    assert response['Cache-Control'] == 'private, no-store'


def test_unknown_location_only_global_and_query_cannot_grant_access(tree):
    state, district, _ = tree
    public = make_poll()
    regional = make_poll(coverage_level='district', state=state, district=district)
    client = APIClient()
    response = client.get('/api/v1/polls/', {'state_id': str(state.pk), 'district_id': str(district.pk)})
    assert [p['id'] for p in response.json()['data']] == [str(public.pk)]
    assert client.get(f'/api/v1/polls/{regional.pk}/').status_code == 404
    assert client.post(f'/api/v1/polls/{regional.pk}/vote/', {'choice': 'a', 'district_id': str(district.pk)},
                       format='json').status_code == 403
    assert not regional.votes.exists()


def test_authenticated_detail_and_vote_use_same_audience(tree, user):
    state, district, other = tree
    client = client_for(user)
    for location, expected in ((district, 200), (other, 403)):
        poll = make_poll(coverage_level='district', state=state, district=location)
        assert client.get(f'/api/v1/polls/{poll.pk}/').status_code == (200 if expected == 200 else 404)
        response = client.post(f'/api/v1/polls/{poll.pk}/vote/', {'choice': 'a'}, format='json')
        assert response.status_code == expected, response.content


def test_registered_guest_needs_secret_but_not_push_opt_in(tree):
    state, district, _ = tree
    poll = make_poll(coverage_level='district', state=state, district=district)
    device = NotificationService.register_guest_device({'device_id': 'poll-install',
        'fcm_token': 'valid_poll_install_token_abcdefghijklmnopqrstuvwxyz',
        'state': state.name_en, 'district': district.name_en, 'preferences': {'enabled': False}})
    client = APIClient()
    assert client.get(f'/api/v1/polls/{poll.pk}/', HTTP_X_DEVICE_ID=device.device_id).status_code == 404
    assert client.get(f'/api/v1/polls/{poll.pk}/', HTTP_X_DEVICE_ID=device.device_id,
                       HTTP_X_INSTALLATION_SECRET='wrong').status_code == 403
    headers = {'HTTP_X_DEVICE_ID': device.device_id, 'HTTP_X_INSTALLATION_SECRET': device.registration_secret}
    assert client.get(f'/api/v1/polls/{poll.pk}/', **headers).status_code == 200
    assert client.post(f'/api/v1/polls/{poll.pk}/vote/', {'choice': 'a'}, format='json', **headers).status_code == 200
    assert client.post(f'/api/v1/polls/{poll.pk}/vote/', {'choice': 'b'}, format='json', **headers).status_code == 400


def test_village_parents_are_used_and_inactive_hierarchy_fails_closed(tree, user):
    state, district, _ = tree
    mandal = Subdistrict.objects.create(district=district, name_en='Mandal', slug='mandal')
    village = Village.objects.create(subdistrict=mandal, name_en='Village', slug='village')
    user.canonical_district, user.canonical_village = None, village
    user.save()
    poll = make_poll(coverage_level='district', state=state, district=district)
    assert client_for(user).get(f'/api/v1/polls/{poll.pk}/').status_code == 200
    district.is_active = False
    district.save()
    assert client_for(user).get(f'/api/v1/polls/{poll.pk}/').status_code == 404


def test_state_only_reader_does_not_receive_district_poll(tree, user):
    state, district, _ = tree
    user.canonical_state, user.canonical_district = state, None
    user.save()
    poll = make_poll(coverage_level='district', state=state, district=district)
    assert client_for(user).get(f'/api/v1/polls/{poll.pk}/').status_code == 404


def test_admin_creates_district_poll_and_validates_parent(tree, admin_client):
    state, district, _ = tree
    payload = {'question': 'Local priorities?', 'options': ['Water', 'Roads'],
        'coverage_level': 'district', 'state_id': str(state.pk), 'district_id': str(district.pk)}
    response = admin_client.post('/admin/api/polls/', payload, format='json')
    assert response.status_code == 201, response.content
    assert response.json()['data']['district_id'] == str(district.pk)
    other = State.objects.create(name_en='Other', slug='other', code='OT')
    payload['state_id'] = str(other.pk)
    assert admin_client.post('/admin/api/polls/', payload, format='json').status_code == 400
    payload.pop('district_id')
    assert admin_client.post('/admin/api/polls/', payload, format='json').status_code == 400


def test_metadata_patch_and_unchanged_options_never_reset_votes(admin_client):
    serializer = PollCreateSerializer(data={'question': 'Choose?', 'options': ['A', 'B']})
    assert serializer.is_valid(), serializer.errors
    poll = serializer.save()
    option = poll.options.first()
    UserVote.objects.create(poll=poll, option=option, choice=str(option.pk), voter_key='device:voter')
    option.vote_count = 1
    option.save()
    for payload in ({'is_active': False}, {'options': ['A', 'B']}, {'article': None}):
        response = admin_client.patch(f'/admin/api/polls/{poll.pk}/', payload, format='json')
        assert response.status_code == 200, response.content
    assert poll.votes.count() == 1
    option.refresh_from_db()
    assert option.vote_count == 1
    for payload in ({'options': ['C', 'D']}, {'option_a': 'Changed'}, {'question': 'New meaning?'},
                    {'coverage_level': 'state'}):
        assert admin_client.patch(f'/admin/api/polls/{poll.pk}/', payload, format='json').status_code == 400
    assert poll.votes.count() == 1


def test_expired_list_reopen_and_reset(admin_client):
    poll = make_poll(ends_at=timezone.now() - timedelta(hours=1))
    assert not APIClient().get('/api/v1/polls/').json()['data']
    assert APIClient().post(f'/api/v1/polls/{poll.pk}/vote/', {'choice': 'a'}, format='json').status_code == 400
    response = admin_client.post(f'/admin/api/polls/{poll.pk}/reopen/')
    assert response.status_code == 200, response.content
    assert response.json()['data']['ends_at'] is None
    assert APIClient().post(f'/api/v1/polls/{poll.pk}/vote/', {'choice': 'a'}, format='json').status_code == 200
    response = admin_client.post(f'/admin/api/polls/{poll.pk}/reset-votes/')
    assert response.status_code == 200 and response.json()['data']['total_votes'] == 0
    assert not poll.votes.exists()


def test_unchanged_options_keep_ids_and_invalid_duplicates_rejected(admin_client):
    data = {'question': 'Choose?', 'options': ['A', 'B']}
    response = admin_client.post('/admin/api/polls/', data, format='json')
    poll = Poll.objects.get(pk=response.json()['data']['id'])
    ids = list(poll.options.values_list('pk', flat=True))
    assert admin_client.patch(f'/admin/api/polls/{poll.pk}/', data, format='json').status_code == 200
    assert list(poll.options.values_list('pk', flat=True)) == ids
    data['options'] = ['same', 'SAME']
    assert admin_client.post('/admin/api/polls/', data, format='json').status_code == 400


def test_cursor_paginates_more_than_twenty_polls():
    for _ in range(23):
        make_poll()
    client = APIClient()
    first = client.get('/api/v1/polls/').json()
    assert len(first['data']) == 20 and first['meta']['next']
    second = client.get(first['meta']['next']).json()
    assert len(second['data']) == 3
    assert not {p['id'] for p in first['data']} & {p['id'] for p in second['data']}


def test_regional_poll_not_exposed_in_anonymous_share_preview(tree):
    poll = make_poll(coverage_level='state', state=tree[0])
    assert APIClient().get(f'/poll/{poll.pk}/').status_code == 404


def test_universal_search_poll_section_obeys_saved_audience(tree, user):
    from apps.search.services import SearchService
    global_poll = make_poll()
    regional = make_poll(coverage_level='district', state=tree[0], district=tree[1])
    make_poll(coverage_level='district', state=tree[0], district=tree[2])
    make_poll(ends_at=timezone.now() - timedelta(hours=1))
    assert {p.pk for p in SearchService.search_universal('improvement')['polls']} == {global_poll.pk}
    assert {p.pk for p in SearchService.search_universal('improvement', user=user)['polls']} == {global_poll.pk, regional.pk}


def test_guest_search_poll_credentials_do_not_change_article_search(tree):
    global_poll = make_poll()
    regional = make_poll(coverage_level='district', state=tree[0], district=tree[1])
    device = NotificationService.register_guest_device({'device_id': 'search-poll-install',
        'fcm_token': 'valid_search_poll_token_abcdefghijklmnopqrstuvwxyz',
        'state': tree[0].name_en, 'district': tree[1].name_en})
    client = APIClient()
    for secret, expected in (('wrong', {str(global_poll.pk)}),
                             (device.registration_secret, {str(global_poll.pk), str(regional.pk)})):
        response = client.get('/api/v1/search/', {'q': 'improvement'},
            HTTP_X_DEVICE_ID=device.device_id, HTTP_X_INSTALLATION_SECRET=secret)
        assert response.status_code == 200, response.content
        assert {p['id'] for p in response.json()['data']['sections']['polls']} == expected
        assert response['Cache-Control'] == 'private, no-store'


def test_edit_revalidates_when_vote_arrives_after_initial_validation():
    from rest_framework.exceptions import ValidationError
    poll = make_poll()
    edit = PollCreateSerializer(poll, data={'options': ['New A', 'New B']}, partial=True)
    assert edit.is_valid(), edit.errors
    UserVote.objects.create(poll=poll, choice='a', voter_key='late-voter')
    with pytest.raises(ValidationError):
        edit.save()
    assert poll.votes.count() == 1
    poll.refresh_from_db()
    assert poll.option_a == 'Roads'


def test_admin_vote_html_escapes_labels():
    from django.contrib import admin
    import apps.polls.admin  # noqa: F401
    poll = make_poll()
    PollOption.objects.create(poll=poll, label='<script>alert(1)</script>', vote_count=1)
    html = str(admin.site._registry[Poll].vote_bar_display(poll))
    assert '<script>' not in html and '&lt;script&gt;' in html


@pytest.mark.django_db(transaction=True)
def test_postgres_vote_and_reset_are_consistent():
    from concurrent.futures import ThreadPoolExecutor
    from django.contrib.auth.models import AnonymousUser
    from django.db import close_old_connections, connection
    from apps.polls.services import PollService
    if connection.vendor != 'postgresql':
        pytest.skip('Requires PostgreSQL row-lock semantics.')
    poll = make_poll()

    def action(kind):
        close_old_connections()
        try:
            if kind == 'vote':
                PollService.submit_vote(user=AnonymousUser(), poll_id=poll.pk, voter_key='race-voter', choice='a')
            else:
                PollService.manage(poll.pk, 'reset')
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(action, ['vote', 'reset']))
    poll.refresh_from_db()
    assert poll.vote_a_count == poll.votes.count()
