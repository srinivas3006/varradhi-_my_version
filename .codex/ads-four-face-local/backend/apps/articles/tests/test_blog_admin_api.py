import pytest
from rest_framework.test import APIClient

from apps.articles.models import Blog
from apps.categories.models import Category


pytestmark = pytest.mark.django_db


def _client_for(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def test_admin_blog_crud_and_public_listing(django_user_model):
    admin = django_user_model.objects.create_user(email='blog-admin@example.com', password='pass12345', is_admin=True)
    category = Category.objects.create(slug='blogs', name='Blogs')
    client = _client_for(admin)

    create = client.post(
        '/admin/api/articles/blogs/',
        {
            'title': 'Short Blog',
            'slug': 'short-blog',
            'content': 'This is a short backend verified blog.',
            'category': str(category.id),
            'is_published': True,
        },
        format='json',
    )

    assert create.status_code == 201, create.content
    blog_id = create.json()['data']['id']
    assert Blog.objects.get(id=blog_id).author == admin

    public = APIClient().get('/api/v1/articles/blogs/')
    assert [item['title'] for item in public.json()['data']] == ['Short Blog']

    patch = client.patch(f'/admin/api/articles/blogs/{blog_id}/', {'title': 'Updated Blog'}, format='json')
    assert patch.status_code == 200
    assert patch.json()['data']['title'] == 'Updated Blog'

    delete = client.delete(f'/admin/api/articles/blogs/{blog_id}/')
    assert delete.status_code == 204
    assert APIClient().get('/api/v1/articles/blogs/').json()['data'] == []


def test_admin_blog_rejects_long_content(django_user_model):
    admin = django_user_model.objects.create_user(email='blog-admin-long@example.com', password='pass12345', is_admin=True)
    payload = {
        'title': 'Too Long',
        'slug': 'too-long',
        'content': ' '.join(['word'] * 61),
        'is_published': True,
    }

    response = _client_for(admin).post('/admin/api/articles/blogs/', payload, format='json')

    assert response.status_code == 400
    assert 'content' in response.json()['errors']['details']


def test_non_admin_cannot_create_blog(django_user_model):
    user = django_user_model.objects.create_user(email='blog-user@example.com', password='pass12345')

    response = _client_for(user).post('/admin/api/articles/blogs/', {'title': 'Nope'}, format='json')

    assert response.status_code == 403

