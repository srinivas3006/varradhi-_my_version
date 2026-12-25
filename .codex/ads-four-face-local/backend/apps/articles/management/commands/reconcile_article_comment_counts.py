from django.core.management.base import BaseCommand
from django.db.models import Count

from apps.articles.models import Article, ArticleComment


class Command(BaseCommand):
    help = 'Rebuild Article comment_count from published ArticleComment source of truth.'

    def add_arguments(self, parser):
        parser.add_argument('--article-id', dest='article_id', help='Limit reconciliation to one article UUID.')
        parser.add_argument('--batch-size', dest='batch_size', type=int, default=1000)

    def handle(self, *args, **options):
        article_id = options.get('article_id')
        batch_size = max(1, int(options.get('batch_size') or 1000))
        queryset = Article.all_objects.only('id', 'comment_count').order_by('id')
        if article_id:
            queryset = queryset.filter(id=article_id)

        processed = 0
        updated = 0
        batch = []
        for article in queryset.iterator(chunk_size=batch_size):
            batch.append(article)
            if len(batch) >= batch_size:
                updated += self._reconcile_batch(batch)
                processed += len(batch)
                batch = []
        if batch:
            updated += self._reconcile_batch(batch)
            processed += len(batch)
        self.stdout.write(self.style.SUCCESS(f'Reconciled article comment counts: processed={processed} updated={updated}'))

    @staticmethod
    def _reconcile_batch(articles):
        article_ids = [article.id for article in articles]
        counts = {
            row['article_id']: row['total']
            for row in (
                ArticleComment.objects
                .filter(
                    article_id__in=article_ids,
                    status=ArticleComment.Status.PUBLISHED,
                    deleted_at__isnull=True,
                )
                .values('article_id')
                .annotate(total=Count('id'))
            )
        }
        changed = []
        for article in articles:
            total = int(counts.get(article.id, 0) or 0)
            if article.comment_count != total:
                article.comment_count = total
                changed.append(article)
        if changed:
            Article.all_objects.bulk_update(changed, ['comment_count'])
        return len(changed)

