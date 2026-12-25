from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.articles.models import Article
from apps.categories.models import Category
from apps.polls.models import Poll, PollOption, UserVote


@override_settings(
    CACHES={
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'poll-tests',
        }
    }
)
class PollVoteTests(APITestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            email='polluser@example.com',
            password='StrongPass123!',
            full_name='Poll User',
        )
        self.category = Category.objects.create(name='Tech', slug='tech')
        self.article = Article.objects.create(
            title='Poll Article',
            slug='poll-article',
            summary='Summary',
            content='Poll article content',
            category=self.category,
            status=Article.StatusChoice.PUBLISHED,
            published_at=timezone.now(),
            language='en',
        )
        self.poll = Poll.objects.create(
            question='A or B?',
            option_a='A',
            option_b='B',
            article=self.article,
            is_active=True,
        )
        self.admin_user = User.objects.create_user(
            email='poll-vote-admin@example.com',
            password='StrongPass123!',
            is_admin=True,
            is_staff=True,
        )

    def test_authenticated_user_can_vote_once(self):
        self.client.force_authenticate(user=self.user)
        vote_resp = self.client.post(
            f'/api/v1/polls/{self.poll.id}/vote/',
            {'choice': 'a'},
            format='json',
        )
        self.assertEqual(vote_resp.status_code, status.HTTP_200_OK)

        duplicate_resp = self.client.post(
            f'/api/v1/polls/{self.poll.id}/vote/',
            {'choice': 'b'},
            format='json',
        )
        self.assertEqual(duplicate_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_public_device_can_vote_once(self):
        vote_resp = self.client.post(
            f'/api/v1/polls/{self.poll.id}/vote/',
            {'choice': 'a'},
            format='json',
            HTTP_X_DEVICE_ID='apk-device-1',
        )
        self.assertEqual(vote_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(vote_resp.json()['data']['total_votes'], 1)

        duplicate_resp = self.client.post(
            f'/api/v1/polls/{self.poll.id}/vote/',
            {'choice': 'b'},
            format='json',
            HTTP_X_DEVICE_ID='apk-device-1',
        )
        self.assertEqual(duplicate_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_admin_can_create_multi_option_poll_and_public_can_vote_by_option_id(self):
        admin = get_user_model().objects.create_user(
            email='poll-admin@example.com',
            password='StrongPass123!',
            is_admin=True,
        )
        self.client.force_authenticate(user=admin)
        create_resp = self.client.post(
            '/api/v1/polls/admin/',
            {
                'question': 'Best local issue?',
                'options': ['Roads', 'Water', 'Power', 'Schools'],
                'is_active': True,
            },
            format='json',
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED, create_resp.content)
        poll_id = create_resp.json()['data']['id']
        options = create_resp.json()['data']['options']
        self.assertEqual([option['label'] for option in options], ['Roads', 'Water', 'Power', 'Schools'])

        self.client.force_authenticate(user=None)
        vote_resp = self.client.post(
            f'/api/v1/polls/{poll_id}/vote/',
            {'option_id': options[2]['id']},
            format='json',
            HTTP_X_DEVICE_ID='apk-device-2',
        )
        self.assertEqual(vote_resp.status_code, status.HTTP_200_OK, vote_resp.content)
        data = vote_resp.json()['data']
        voted = next(option for option in data['options'] if option['id'] == options[2]['id'])
        self.assertEqual(voted['vote_count'], 1)
        self.assertEqual(data['user_vote_option_id'], options[2]['id'])

    def test_admin_namespace_can_create_multi_option_poll(self):
        admin = get_user_model().objects.create_user(
            email='poll-admin-route@example.com',
            password='StrongPass123!',
            is_admin=True,
        )
        self.client.force_authenticate(user=admin)

        response = self.client.post(
            '/admin/api/polls/',
            {
                'question': 'Choose one',
                'options': ['One', 'Two', 'Three'],
                'is_active': True,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.content)
        self.assertEqual(
            [option['label'] for option in response.json()['data']['options']],
            ['One', 'Two', 'Three'],
        )

    def test_non_admin_cannot_create_poll_from_admin_namespace(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            '/admin/api/polls/',
            {
                'question': 'Nope',
                'options': ['One', 'Two'],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_poll_list_shows_public_device_vote(self):
        option = PollOption.objects.create(poll=self.poll, label='Option C', sort_order=2)
        self.client.post(
            f'/api/v1/polls/{self.poll.id}/vote/',
            {'option_id': str(option.id)},
            format='json',
            HTTP_X_DEVICE_ID='apk-device-3',
        )

        response = self.client.get('/api/v1/polls/', HTTP_X_DEVICE_ID='apk-device-3')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        item = response.json()['data'][0]
        self.assertEqual(item['user_vote_option_id'], str(option.id))

    def test_admin_can_list_and_retrieve_poll_votes(self):
        option = PollOption.objects.create(poll=self.poll, label='Option C', sort_order=2)
        vote = UserVote.objects.create(
            poll=self.poll,
            option=option,
            choice=str(option.id),
            voter_key='sensitive-device-voter-key',
        )
        self.client.force_authenticate(user=self.admin_user)

        listed = self.client.get(f'/admin/api/polls/votes/?poll={self.poll.id}&option={option.id}')
        detail = self.client.get(f'/admin/api/polls/votes/{vote.id}/')

        self.assertEqual(listed.status_code, status.HTTP_200_OK, listed.content)
        self.assertEqual(listed.data['results'][0]['id'], str(vote.id))
        self.assertEqual(listed.data['results'][0]['option_label'], option.label)
        self.assertNotIn('voter_key', listed.data['results'][0])
        self.assertNotIn('sensitive-device-voter-key', str(listed.data))
        self.assertEqual(detail.status_code, status.HTTP_200_OK, detail.content)
        self.assertEqual(detail.data['id'], str(vote.id))

    def test_poll_vote_admin_endpoint_requires_admin(self):
        self.assertIn(self.client.get('/admin/api/polls/votes/').status_code, {401, 403})
        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.client.get('/admin/api/polls/votes/').status_code, status.HTTP_403_FORBIDDEN)
