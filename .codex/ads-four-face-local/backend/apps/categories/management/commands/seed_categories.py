from __future__ import annotations

from typing import Any

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = 'Seed standard categories (idempotent)'

    def handle(self, *args: Any, **options: Any) -> None:
        from apps.categories.models import Category

        slugs = [
            'general',
            'technology',
            'sports',
            'business',
            'entertainment',
            'health',
            'science',
            'politics',
        ]

        created = 0
        for idx, slug in enumerate(slugs):
            defaults = {
                'name': slug.replace('-', ' ').title(),
                'is_active': True,
                'sort_order': idx,
            }
            obj, was_created = Category.objects.get_or_create(slug=slug, defaults=defaults)
            if was_created:
                created += 1
                self.stdout.write(self.style.SUCCESS(f'Created category: {slug}'))
            else:
                self.stdout.write(f'Exists: {slug}')

        self.stdout.write(self.style.SUCCESS(f'Seeding complete. Created: {created}'))
