import pytest

from apps.cms.models import CMSPage


@pytest.mark.django_db
def test_public_cms_html_page_renders_active_allowed_slug(client):
    CMSPage.objects.create(
        title='Contact Us',
        slug='contact-us',
        content='Email: vaaradhinewsapp@gmail.com\nPhone: +91 90140 66807',
        is_active=True,
    )

    response = client.get('/contact-us/')

    assert response.status_code == 200
    assert b'Contact Us' in response.content
    assert b'vaaradhinewsapp@gmail.com' in response.content
    assert b'Editorial Guidelines' in response.content


@pytest.mark.django_db
def test_public_editorial_guidelines_html_page_renders(client):
    CMSPage.objects.create(
        title='Editorial Guidelines',
        slug='editorial-guidelines',
        content='Citizen posts are reviewed before publishing.',
        is_active=True,
    )

    response = client.get('/editorial-guidelines/')

    assert response.status_code == 200
    assert b'Editorial Guidelines' in response.content
    assert b'Citizen posts are reviewed before publishing.' in response.content


@pytest.mark.django_db
def test_public_cms_html_page_hides_inactive_page(client):
    CMSPage.objects.create(
        title='Contact Us',
        slug='contact-us',
        content='Hidden',
        is_active=False,
    )

    response = client.get('/contact-us/')

    assert response.status_code == 404

