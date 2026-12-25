from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Count, Q

from apps.articles.models import Article, ArticleReaction


class Command(BaseCommand):
    help = 'Rebuild Article like_count/dislike_count from ArticleReaction source of truth.'

    def add_arguments(self, parser):
        parser.add_argument('--article-id', dest='article_id', default='', help='Optional article UUID to reconcile.')
        parser.add_argument('--batch-size', dest='batch_size', type=int, default=1000)

    def handle(self, *args, **options):
        article_id = (options.get('article_id') or '').strip()
        batch_size = max(1, int(options.get('batch_size') or 1000))
        qs = Article.all_objects.all().only('id', 'like_count', 'dislike_count').order_by('id')
        if article_id:
            qs = qs.filter(id=article_id)

        processed = 0
        updated = 0
        batch = []
        for article in qs.iterator(chunk_size=batch_size):
            batch.append(article)
            if len(batch) >= batch_size:
                updated += self._process_batch(batch)
                processed += len(batch)
                batch = []
        if batch:
            updated += self._process_batch(batch)
            processed += len(batch)

        self.stdout.write(self.style.SUCCESS(f'Reconciled article reaction counts: processed={processed} updated={updated}'))

    @staticmethod
    def _process_batch(articles):
        article_ids = [article.id for article in articles]
        count_rows = (
            ArticleReaction.objects
            .filter(article_id__in=article_ids)
            .values('article_id')
            .annotate(
                like_total=Count('id', filter=Q(reaction_type=ArticleReaction.ReactionType.LIKE)),
                dislike_total=Count('id', filter=Q(reaction_type=ArticleReaction.ReactionType.DISLIKE)),
            )
        )
        counts = {
            row['article_id']: (int(row['like_total'] or 0), int(row['dislike_total'] or 0))
            for row in count_rows
        }
        to_update = []
        for article in articles:
            like_count, dislike_count = counts.get(article.id, (0, 0))
            if article.like_count != like_count or article.dislike_count != dislike_count:
                article.like_count = like_count
                article.dislike_count = dislike_count
                to_update.append(article)
        if not to_update:
            return 0
        with transaction.atomic():
            Article.all_objects.bulk_update(to_update, ['like_count', 'dislike_count'], batch_size=1000)
        return len(to_update)
