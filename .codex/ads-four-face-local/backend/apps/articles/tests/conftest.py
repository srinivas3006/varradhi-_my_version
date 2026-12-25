import pytest
from rest_framework.test import APIClient


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def default_category(db):
    from apps.categories.models import Category
    return Category.objects.create(name='General', slug='general', is_active=True)
