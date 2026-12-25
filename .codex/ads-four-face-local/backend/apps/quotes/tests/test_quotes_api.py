import pytest
from rest_framework.test import APIClient

from apps.quotes.models import Quote


@pytest.mark.django_db
def test_random_quote_is_public_and_enveloped():
    Quote.objects.create(text='Local news matters.', author='VARADHI', is_active=True)

    response = APIClient().get('/api/v1/quotes/random/')

    assert response.status_code == 200
    body = response.json()
    assert body['data']['text'] == 'Local news matters.'
    assert body['data']['author'] == 'VARADHI'
    assert body['meta'] == {}
    assert body['errors'] is None


@pytest.mark.django_db
def test_random_quote_returns_404_when_no_active_quote_exists():
    Quote.objects.create(text='Inactive quote.', author='VARADHI', is_active=False)

    response = APIClient().get('/api/v1/quotes/random/')

    assert response.status_code == 404
    body = response.json()
    assert body['data'] is None
    assert body['errors']['message'] == 'No active quote found.'
