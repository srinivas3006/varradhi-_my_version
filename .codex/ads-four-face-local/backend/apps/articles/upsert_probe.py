def run(total=240):
    """Focused upsert-only probe: build `total` Article instances reusing existing url_hash
    and perform ORM bulk_create(upsert) with the same update_fields logic as the main task.
    Returns a dict with per-chunk metrics and totals.
    """
    import time as _time
    import json as _json
    from django.conf import settings
    from django.db import connection
    from apps.articles.models import Article
    from apps.categories.models import Category

    CHUNK = int(getattr(settings, 'RSS_BULK_CHUNK', 200) or 200)

    # Find template source url_hashes
    qs = Article.objects.filter(url_hash__isnull=False).values_list('url_hash', flat=True)[:total]
    url_hashes = list(qs)
    if not url_hashes:
        return {'error': 'no existing articles with url_hash found; cannot run probe'}
    # Repeat if not enough
    import itertools
    url_hashes = list(itertools.islice(itertools.cycle(url_hashes), total))

    # pick a category
    cat = Category.objects.first()
    if not cat:
        # try to derive from existing article
        template = Article.objects.first()
        if not template:
            return {'error': 'no category or template article found'}
        cat = template.category

    # introspect update_fields like tasks.py
    concrete_fields = [f for f in Article._meta.get_fields() if getattr(f, 'concrete', False) and not getattr(f, 'many_to_many', False)]
    update_field_names = [f.name for f in concrete_fields if getattr(f, 'column', getattr(f, 'attname', f.name)) not in ('id', 'url_hash', 'created_at')]

    instances = []
    import uuid as _uuid
    for idx, uh in enumerate(url_hashes):
        inst = Article(
            # new PK will be generated automatically if omitted
            title=f'probe {idx}',
            slug=f'probe-{idx}-{uh[:8]}',
            content='probe',
            category=cat,
            url_hash=uh,
        )
        instances.append(inst)

    chunk_metrics = []
    t_native_start = _time.monotonic()
    for i in range(0, len(instances), CHUNK):
        batch = instances[i:i+CHUNK]
        chunk_index = (i // CHUNK) + 1
        t0 = _time.monotonic()
        try:
            Article.objects.bulk_create(batch, batch_size=len(batch), update_conflicts=True, update_fields=update_field_names, unique_fields=['url_hash'])
        except Exception as e:
            return {'error': 'bulk_create failed', 'exception': str(e)}
        t1 = _time.monotonic()
        dur = t1 - t0
        rps = (len(batch) / dur) if dur > 0 else None
        metric = {'chunk_index': chunk_index, 'rows': len(batch), 'chunk_size': CHUNK, 'duration': dur, 'rows_per_sec': rps}
        chunk_metrics.append(metric)
        try:
            from apps.core.utils.logging import logger
            logger.info(_json.dumps({'message': 'UPSERT_PROBE_CHUNK', **metric}))
        except Exception:
            pass
    t_native_end = _time.monotonic()
    native_total = t_native_end - t_native_start

    result = {'chunks': chunk_metrics, 'native_total': native_total, 'sum_chunk_durations': sum([c['duration'] for c in chunk_metrics])}
    return result
