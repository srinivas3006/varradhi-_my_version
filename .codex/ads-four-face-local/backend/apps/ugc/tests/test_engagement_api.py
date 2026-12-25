import pytest
from rest_framework.test import APIClient

from apps.ugc.models import UGCBookmark, UGCReaction, UserNewsSubmission

pytestmark = pytest.mark.django_db


@pytest.fixture
def author(django_user_model):
    return django_user_model.objects.create_user(
        email='ugc-engagement-author@example.com',
        password='StrongPass123!',
    )


@pytest.fixture
def reader(django_user_model):
    return django_user_model.objects.create_user(
        email='ugc-engagement-reader@example.com',
        password='StrongPass123!',
    )


@pytest.fixture
def submission(author):
    return UserNewsSubmission.objects.create(
        user=author,
        mobile='9876543210',
        title='Citizen engagement story',
        description='Verified local update',
        language='en',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        state='Telangana',
        district='Suryapet',
        country='India',
        status=UserNewsSubmission.Status.APPROVED,
        mobile_verified=True,
        media_metadata={'publication_level': 'global'},
    )


def _auth_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def test_guest_can_like_switch_and_remove_reaction(submission):
    client = APIClient()
    url = f'/api/v1/ugc/{submission.id}/reaction/'

    liked = client.put(url, {'reaction_type': 'like'}, format='json', HTTP_X_DEVICE_ID='device-1')
    disliked = client.put(url, {'reaction_type': 'dislike'}, format='json', HTTP_X_DEVICE_ID='device-1')
    removed = client.delete(url, HTTP_X_DEVICE_ID='device-1')

    assert liked.status_code == 200, liked.content
    assert liked.json()['data']['like_count'] == 1
    assert disliked.status_code == 200, disliked.content
    assert disliked.json()['data']['like_count'] == 0
    assert disliked.json()['data']['dislike_count'] == 1
    assert removed.status_code == 200, removed.content
    assert removed.json()['data']['my_reaction'] is None
    assert removed.json()['data']['dislike_count'] == 0
    assert UGCReaction.objects.filter(submission=submission).count() == 0


def test_guest_reaction_requires_device_id(submission):
    response = APIClient().put(
        f'/api/v1/ugc/{submission.id}/reaction/',
        {'reaction_type': 'like'},
        format='json',
    )
    assert response.status_code == 400
    assert response.json()['errors']['details']['device_id'] == 'X-Device-ID is required for guest reactions.'


def test_reaction_requires_approved_submission(author):
    pending = UserNewsSubmission.objects.create(
        user=author,
        mobile='9876543210',
        title='Pending story',
        description='Not public',
        content_type=UserNewsSubmission.ContentType.TEXT,
        location_lat='17.385044',
        location_lon='78.486671',
        status=UserNewsSubmission.Status.PENDING_REVIEW,
        mobile_verified=True,
    )
    response = APIClient().put(
        f'/api/v1/ugc/{pending.id}/reaction/',
        {'reaction_type': 'like'},
        format='json',
        HTTP_X_DEVICE_ID='device-2',
    )
    assert response.status_code == 404
    assert response.json()['errors']['message'] == 'Submission not found.'


def test_authenticated_feed_returns_reaction_and_bookmark_state(submission, reader):
    client = _auth_client(reader)
    reaction_url = f'/api/v1/ugc/{submission.id}/reaction/'
    bookmark_url = f'/api/v1/ugc/{submission.id}/bookmark/toggle/'

    assert client.put(reaction_url, {'reaction_type': 'like'}, format='json').status_code == 200
    bookmarked = client.post(bookmark_url, format='json')
    feed = client.get('/api/v1/ugc/feed/')

    assert bookmarked.status_code == 201, bookmarked.content
    assert bookmarked.json()['data'] == {'bookmarked': True}
    assert feed.status_code == 200, feed.content
    item = feed.json()['data'][0]
    assert item['like_count'] == 1
    assert item['dislike_count'] == 0
    assert item['my_reaction'] == 'like'
    assert item['is_liked_by_user'] is True
    assert item['is_disliked_by_user'] is False
    assert item['is_bookmarked'] is True

    unbookmarked = client.post(bookmark_url, format='json')
    assert unbookmarked.status_code == 200
    assert unbookmarked.json()['data'] == {'bookmarked': False}
    assert not UGCBookmark.objects.filter(submission=submission, user=reader).exists()


def test_ugc_bookmark_requires_login(submission):
    response = APIClient().post(f'/api/v1/ugc/{submission.id}/bookmark/toggle/')
    assert response.status_code == 401
