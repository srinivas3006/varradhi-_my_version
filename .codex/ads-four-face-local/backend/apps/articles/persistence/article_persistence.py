from __future__ import annotations

import logging

from django.conf import settings

from apps.core.utils.logging import structured_log

logger = logging.getLogger(__name__)

def persist_articles(normalized_items: list, default_category=None, categories_cache=None, mark_regional: bool = False, db_connection_initialized: bool = False):
    """Persist normalized items into the Article model.

    Behavior:
    - Idempotent: dedupe by canonical `url_hash` using ArticleService.build_url_hash
    - Generates a unique `slug` for new articles
    - Marks external imports as `published` and sets `published_at`
    - Logs structured events at each stage and surfaces exceptions

    Returns: (fetched, skipped, failed)
    """
    from django.utils.text import slugify
    from django.db import transaction, IntegrityError
    from django.utils import timezone as _timezone
    from apps.articles.models import Article
    from apps.articles.services import ArticleService
    from apps.articles.utils import normalize_location_tags
    from apps.articles.normalization import parse_article_datetime

    fetched = 0
    skipped = 0
    failed = 0
    processed = 0
    created_count = 0
    updated_count = 0
    # verbosity control
    try:
        from django.conf import settings as _dj_settings
        RSS_VERBOSE = bool(getattr(_dj_settings, 'RSS_VERBOSE_LOGS', False))
        DEBUG = bool(getattr(_dj_settings, 'DEBUG', False))
    except Exception:
        RSS_VERBOSE = False
        DEBUG = False

    import time as _time
    import traceback as _traceback
    # Timers for profiling
    prof = {
        'start': _time.monotonic(),
        'db_lookup': 0.0,
        'thumbnail': 0.0,
        'db_write': 0.0,
        'processing': 0.0,
    }

    try:
        structured_log('info', 'LIVE_NEWS_PERSIST_START', default_category=str(default_category) if default_category is not None else None, items=(len(normalized_items) if normalized_items else 0))
    except Exception:
        pass

    # initialize DB connection once before preprocessing to avoid per-item overhead
    # Only ensure connection here when caller did not already initialize it.
    try:
        from django.db import connection
        try:
            if not db_connection_initialized:
                try:
                    if getattr(connection, 'connection', None) is None:
                        connection.ensure_connection()
                    try:
                        structured_log('info', 'RSS_DB_CONNECTION_INIT')
                    except Exception:
                        logger.info('RSS_DB_CONNECTION_INIT')
                except Exception:
                    pass
        except Exception:
            pass
    except Exception:
        pass

    # Preload existing articles by url_hash to avoid per-item DB lookups and heavy locks
    try:
        url_hash_map = {}
        url_hashes = []
        for itm in (normalized_items or []):
            try:
                url_candidate = itm.get('url') or itm.get('source_url') or itm.get('link') or ''
                if not url_candidate:
                    continue
                try:
                    uh = ArticleService.build_url_hash(url_candidate)
                except Exception:
                    import hashlib as _hashlib
                    uh = _hashlib.sha256((url_candidate or '').encode('utf-8')).hexdigest()
                if uh:
                    url_hash_map.setdefault(uh, []).append(url_candidate)
                    url_hashes.append(uh)
            except Exception:
                continue
        if url_hashes:
            t0 = _time.monotonic()
            existing_qs = Article.all_objects.filter(url_hash__in=url_hashes).only('id', 'url_hash', 'title', 'content', 'summary', 'thumbnail_url', 'source_url', 'source_name', 'provider', 'status', 'published_at', 'category_id', 'language', 'is_regional', 'is_featured', 'is_breaking', 'priority_score', 'slug')
            existing_map = {a.url_hash: a for a in existing_qs}
            prof['db_lookup'] = _time.monotonic() - t0
            try:
                structured_log('info', 'RSS_STAGE_DURATION', stage='db_lookup', duration=prof['db_lookup'])
            except Exception:
                logger.info('RSS_STAGE_DURATION db_lookup %s', prof['db_lookup'])
        else:
            existing_map = {}
    except Exception:
        existing_map = {}

    # Lightweight location inference for normalized items missing explicit state/district.
    try:
        from apps.articles.location_classifier import classify_text
        for itm in (normalized_items or []):
            try:
                # If RSS source already provided a state/district, skip
                if itm.get('_state') or itm.get('is_regional'):
                    continue
                title = itm.get('title') or itm.get('headline') or ''
                description = itm.get('description') or itm.get('summary') or ''
                content = itm.get('content') or description or ''
                res = classify_text(title, description, content)
                if res.get('state'):
                    itm['_state'] = res.get('state')
                if res.get('district'):
                    itm['_district'] = res.get('district')
                itm['is_regional'] = bool(res.get('is_regional'))
                # preserve matched keywords for downstream indexing
                if res.get('matched_keywords'):
                    itm['location_tags'] = res.get('matched_keywords')
            except Exception:
                continue
    except Exception:
        pass

    # --- Preprocessing: provider/category/thumbnail/flags in parallel to reduce wall-time ---
    pre_map = {}
    agg_phase = {'provider': 0.0, 'category': 0.0, 'thumbnail': 0.0, 'flags': 0.0, 'normalization': 0.0, 'html_fetch': 0.0}
    t_pre_start = _time.monotonic()
    try:
        from concurrent.futures import ThreadPoolExecutor
        import threading
        import os

        thumb_lock = threading.Lock()
        provider_lock = threading.Lock()

        def _preprocess_item(idx, itm):
            res = {}
            tstart = _time.monotonic()
            # normalization-ish timings
            try:
                t0 = _time.monotonic()
                url = itm.get('url') or itm.get('source_url') or itm.get('link') or ''
                title = (itm.get('title') or itm.get('headline') or '')[:1000]
                description = (itm.get('description') or '')
                content = itm.get('content') or description or ''
                res['url'] = url
                res['title'] = title
                res['description'] = description
                res['content'] = content
                agg_phase['normalization'] += (_time.monotonic() - t0)
            except Exception:
                pass

            # provider resolution (cached in utils)
            try:
                t0 = _time.monotonic()
                from apps.articles.utils import resolve_provider, extract_thumbnail
                provider_resolved = resolve_provider(res.get('url'))
                agg_phase['provider'] += (_time.monotonic() - t0)
                res['provider_resolved'] = provider_resolved or ''
            except Exception:
                res['provider_resolved'] = ''

            # thumbnail extraction (avoid network fetch during ingest)
            try:
                t0 = _time.monotonic()
                extracted_thumb, thumb_source = extract_thumbnail(itm or {}, res.get('content'), allow_fetch=False)
                agg_phase['thumbnail'] += (_time.monotonic() - t0)
                res['thumbnail'] = (itm.get('urlToImage') or '') or (extracted_thumb or '')
                res['thumb_source'] = thumb_source
            except Exception:
                res['thumbnail'] = itm.get('urlToImage') or ''
                res['thumb_source'] = None

            # category slug resolution (cached in utils)
            try:
                t0 = _time.monotonic()
                from apps.articles.persistence.category_resolution import resolve_item_category_slug
                source_name = (itm.get('source') or {}).get('name', '')[:200]
                inferred_slug = resolve_item_category_slug(title=res.get('title'), source_name=source_name, feed_name=itm.get('_source'), url=res.get('url'))
                agg_phase['category'] += (_time.monotonic() - t0)
                res['category_slug'] = inferred_slug
                res['source_name'] = source_name
            except Exception:
                res['category_slug'] = 'general'
                res['source_name'] = (itm.get('source') or {}).get('name', '')[:200]

            # flags
            try:
                t0 = _time.monotonic()
                from apps.articles.flags import resolve_article_flags
                flags = resolve_article_flags({
                    'title': res.get('title'),
                    'published_at': None,
                    'breaking': itm.get('breaking'),
                    'top_headline': itm.get('top_headline') or itm.get('topHeadline'),
                    'popularity': itm.get('popularity') or itm.get('popularity_score'),
                    'metadata': itm.get('metadata') or itm.get('meta') or {},
                    'featured': itm.get('featured') or itm.get('is_featured')
                })
                agg_phase['flags'] += (_time.monotonic() - t0)
                res['flags'] = flags
            except Exception:
                res['flags'] = {'is_featured': False, 'is_breaking': False, 'priority_score': 0}

            # published_at and url_hash
            try:
                t0 = _time.monotonic()
                published_raw = itm.get('publishedAt') or itm.get('published_at') or ''
                published_at = None
                try:
                    if published_raw:
                        published_at = parse_article_datetime(published_raw)
                except Exception:
                    published_at = None
                res['published_at'] = published_at
                try:
                    uh = ArticleService.build_url_hash(res.get('url') or '')
                except Exception:
                    import hashlib as _hashlib
                    uh = _hashlib.sha256((res.get('url') or '').encode('utf-8')).hexdigest()
                res['url_hash'] = uh
                agg_phase['normalization'] += (_time.monotonic() - t0)
            except Exception:
                res['published_at'] = None
                res['url_hash'] = ''

            return idx, res

        items = list(normalized_items or [])
        if items:
            max_workers = min(32, (os.cpu_count() or 1) * 4)
            with ThreadPoolExecutor(max_workers=max_workers) as ex:
                # use executor.map for lower overhead and predictable scheduling
                for idx, out in enumerate(ex.map(lambda p: _preprocess_item(p[0], p[1])[1], enumerate(items))):
                    try:
                        pre_map[idx] = out
                    except Exception:
                        continue
        t_pre_end = _time.monotonic()
        preprocess_wall = t_pre_end - t_pre_start
        # emit preprocess total as a stage
        try:
            structured_log('info', 'RSS_STAGE_DURATION', stage='preprocess_total', duration=preprocess_wall)
        except Exception:
            logger.info('RSS_STAGE_DURATION preprocess_total %s', preprocess_wall)
    except Exception:
        pre_map = {}
        t_pre_end = _time.monotonic()
        preprocess_wall = t_pre_end - t_pre_start

    # Bulk-resolve category objects for all inferred slugs to avoid per-item DB calls
    try:
        inferred_slugs = set()
        for v in pre_map.values():
            s = v.get('category_slug')
            if s:
                inferred_slugs.add(s)
        if inferred_slugs:
            try:
                from apps.articles.persistence.category_resolution import preload_category_cache
                categories_cache = preload_category_cache(inferred_slugs, categories_cache)
            except Exception:
                pass
    except Exception:
        pass

    # Ensure a single fallback 'general' category exists to avoid per-item get_or_create
    try:
        try:
            from apps.articles.persistence.category_resolution import ensure_fallback_category
            fallback_category, categories_cache = ensure_fallback_category(categories_cache)
        except Exception:
            fallback_category = None
    except Exception:
        fallback_category = None

    # Emit aggregate summaries for provider and thumbnail sources
    try:
        provider_counts = {}
        thumb_counts = {}
        total_processed = 0
        for v in pre_map.values():
            total_processed += 1
            p = (v.get('provider_resolved') or '').lower() or 'unknown'
            provider_counts[p] = provider_counts.get(p, 0) + 1
            ts = (v.get('thumb_source') or '') or 'none'
            thumb_counts[ts] = thumb_counts.get(ts, 0) + 1
        try:
            structured_log('info', 'RSS_PROVIDER_SUMMARY', processed=total_processed, providers=provider_counts)
        except Exception:
            logger.info('RSS_PROVIDER_SUMMARY processed=%s providers=%s', total_processed, provider_counts)
        try:
            structured_log('info', 'RSS_THUMBNAIL_SUMMARY', processed=total_processed, sources=thumb_counts)
        except Exception:
            logger.info('RSS_THUMBNAIL_SUMMARY processed=%s sources=%s', total_processed, thumb_counts)
    except Exception:
        pass

    # Emit aggregated per-phase timings from preprocessing
    try:
        # Emit detailed stage durations at INFO (one-line per stage)
        mappings = {
            'provider': 'provider_resolve',
            'category': 'category_resolve',
            'thumbnail': 'thumbnail_extract',
            'flags': 'flag_resolve',
            'normalization': 'normalization'
        }
        for phase, dur in agg_phase.items():
            stage_name = mappings.get(phase, phase)
            try:
                structured_log('info', 'RSS_STAGE_DURATION', stage=stage_name, duration=dur)
            except Exception:
                logger.info('RSS_STAGE_DURATION %s %s', stage_name, dur)
        # duplicate preload (db_lookup)
        try:
            structured_log('info', 'RSS_STAGE_DURATION', stage='duplicate_preload', duration=prof.get('db_lookup', 0.0))
        except Exception:
            logger.info('RSS_STAGE_DURATION duplicate_preload %s', prof.get('db_lookup', 0.0))
    except Exception:
        pass

    # Prepare slug cache to avoid querying DB for slug uniqueness repeatedly
    try:
        existing_slugs = set(o.slug for o in existing_map.values() if getattr(o, 'slug', None))
    except Exception:
        existing_slugs = set()

    # Thumbnail extraction cache by source URL
    thumb_cache: dict = {}

    # Staging lists for bulk operations
    to_create = []
    to_update = []
    create_url_hashes = []

    for idx, itm in enumerate(normalized_items or []):
        try:
            # per-item DB ensure removed — connection initialized once prior to preprocessing

            processed += 1
            # Use precomputed preprocessing results when available
            pre = pre_map.get(idx) if isinstance(pre_map, dict) else None
            if not itm:
                skipped += 1
                continue

            if pre is None:
                # Support multiple normalized shapes (newsapi/gnews vs rss_service)
                url = itm.get('url') or itm.get('source_url') or itm.get('link') or itm.get('source_url') or ''
                title = (itm.get('title') or itm.get('headline') or '')[:1000]
                if not url or not title:
                    # Log skipped items for diagnostics
                    skipped += 1
                    try:
                        if RSS_VERBOSE:
                            structured_log('debug', 'rss_item_skipped', url=url or None, title=title or None)
                    except Exception:
                        logger.debug('Skipping item without url/title: %s', itm)
                    continue

                # keep canonical `url` selected above (don't overwrite with possibly-missing raw field)
                title = (itm.get('title') or '')[:1000]
                description = (itm.get('description') or '')
                content = itm.get('content') or description or ''
                thumbnail = itm.get('urlToImage') or ''
                # Centralized thumbnail extraction: prefer structured media fields,
                # fall back to OG/meta or first <img> tag in HTML content.
                extracted_thumb = None
                thumb_source = None
                try:
                    # Avoid expensive parsing if provider already supplied an image
                    source_key = url
                    if not thumbnail and source_key:
                        if source_key in thumb_cache:
                            extracted_thumb, thumb_source = thumb_cache[source_key]
                            thumbnail = (extracted_thumb or thumbnail) or ''
                        else:
                            t_thumb0 = _time.monotonic()
                            try:
                                from apps.articles.utils import extract_thumbnail
                                extracted_thumb, thumb_source = extract_thumbnail(itm or {}, content, allow_fetch=False)
                            except Exception:
                                extracted_thumb = None
                                thumb_source = None
                            prof['thumbnail'] += (_time.monotonic() - t_thumb0)
                            thumb_cache[source_key] = (extracted_thumb, thumb_source)
                            thumbnail = (extracted_thumb or thumbnail) or ''
                except Exception:
                    extracted_thumb = None
                    thumb_source = None
            else:
                # Use precomputed values from parallel stage
                url = pre.get('url')
                title = pre.get('title')
                description = pre.get('description')
                content = pre.get('content')
                thumbnail = pre.get('thumbnail') or ''
                thumb_source = pre.get('thumb_source')
            # Log thumbnail failure when no thumbnail discovered
            try:
                if not thumbnail:
                    try:
                        if RSS_VERBOSE:
                            structured_log('debug', 'RSS_THUMBNAIL_FAILED', title=title, url=url)
                    except Exception:
                        logger.debug('RSS_THUMBNAIL_FAILED %s', url)
                else:
                    try:
                        if RSS_VERBOSE:
                            structured_log('debug', 'RSS_THUMBNAIL_FOUND', title=title, thumbnail=thumbnail)
                            if thumb_source:
                                structured_log('debug', 'RSS_THUMBNAIL_SOURCE', title=title, source=thumb_source)
                    except Exception:
                        if RSS_VERBOSE:
                            logger.debug('RSS_THUMBNAIL_FOUND %s %s', title, thumbnail)
            except Exception:
                pass
            source_name = (itm.get('source') or {}).get('name', '')[:200]
            # Resolve provider from URL (guarantees compact provider key for downstream logic)
            try:
                if pre is None:
                    from apps.articles.utils import resolve_provider
                    provider_resolved = resolve_provider(url)
                else:
                    provider_resolved = pre.get('provider_resolved') or ''
            except Exception:
                provider_resolved = ''

            # Allow upstream normalized item to override provider if present; ensure non-empty when source_url exists
            persisted_provider = (itm.get('provider') or '') or provider_resolved or ''

            # If source_name is missing, try to populate it from resolved provider or hostname
            try:
                if not source_name and persisted_provider:
                    source_name = persisted_provider[:200]
                if not source_name and url:
                    from urllib.parse import urlparse
                    try:
                        src_host = (urlparse(url).netloc or '').lower()
                        if src_host.startswith('www.'):
                            src_host = src_host[4:]
                        source_name = src_host[:200]
                    except Exception:
                        pass
            except Exception:
                pass

            # Emit structured log for provider resolution (debug level to reduce INFO noise)
            try:
                if RSS_VERBOSE:
                    structured_log('debug', 'RSS_PROVIDER_RESOLVED', title=title, source_url=url, resolved_provider=provider_resolved, persisted_provider=persisted_provider)
            except Exception:
                if RSS_VERBOSE:
                    logger.debug('RSS_PROVIDER_RESOLVED %s %s -> %s', title, url, provider_resolved)
            published_raw = itm.get('publishedAt') or itm.get('published_at') or ''
            published_at = None
            try:
                if published_raw:
                    published_at = parse_article_datetime(published_raw)
            except Exception:
                published_at = None

            # Build canonical url hash for deduplication
            try:
                url_hash = ArticleService.build_url_hash(url)
            except Exception:
                # Fallback to a simple sha256 when ArticleService fails
                import hashlib as _hashlib
                url_hash = _hashlib.sha256((url or '').encode('utf-8')).hexdigest()

            # Production debug: log processing
            try:
                if RSS_VERBOSE:
                    lvl = 'debug'
                    structured_log(lvl, 'RSS_PROCESSING', title=title, source=itm.get('source_name') or itm.get('_source'), url_hash=url_hash, url=url)
            except Exception:
                if RSS_VERBOSE:
                    try:
                        logger.log(10, 'RSS_PROCESSING', extra={'title': title, 'source': itm.get('source_name') or itm.get('_source'), 'url_hash': url_hash, 'url': url})
                    except Exception:
                        pass

            # Determine category object: prefer provided default_category or precomputed slug
            category_obj = None
            try:
                if default_category:
                    category_obj = default_category
                elif categories_cache and isinstance(categories_cache, dict):
                    category_obj = categories_cache.get('general')
                # Use precomputed category slug when available to avoid per-item DB calls
                if category_obj is None:
                    try:
                        if pre is not None:
                            inferred = pre.get('category_slug') or 'general'
                            if categories_cache and isinstance(categories_cache, dict) and inferred in categories_cache:
                                category_obj = categories_cache.get(inferred)
                            else:
                                category_obj = None
                        else:
                            from apps.articles.persistence.category_resolution import resolve_item_category_slug
                            inferred = resolve_item_category_slug(title=title, source_name=source_name, feed_name=itm.get('_source'), url=url)
                            if categories_cache and isinstance(categories_cache, dict) and inferred in categories_cache:
                                category_obj = categories_cache.get(inferred)
                            else:
                                try:
                                    from apps.categories.models import Category
                                    category_obj = Category.objects.filter(slug=inferred).first() or None
                                    if category_obj and categories_cache is not None and isinstance(categories_cache, dict):
                                        categories_cache.setdefault(inferred, category_obj)
                                except Exception:
                                    category_obj = None
                        if category_obj:
                            try:
                                if RSS_VERBOSE:
                                    structured_log('debug', 'RSS_CATEGORY_RESOLVED', title=title, url=url, category=getattr(category_obj, 'slug', None), resolved_by='cache' if pre is not None else 'heuristic')
                            except Exception:
                                if RSS_VERBOSE:
                                    logger.debug('RSS_CATEGORY_RESOLVED %s -> %s', title, getattr(category_obj, 'slug', None))
                    except Exception:
                        pass
            except Exception:
                category_obj = None

            # fallback_category resolved earlier in bulk to avoid per-item DB calls

            # Compute featured/breaking flags using centralized resolver (use precomputed when available)
            try:
                if pre is not None and pre.get('flags') is not None:
                    flags = pre.get('flags')
                else:
                    from apps.articles.flags import resolve_article_flags
                    flags = resolve_article_flags({
                        'title': title,
                        'published_at': published_at,
                        'breaking': itm.get('breaking'),
                        'top_headline': itm.get('top_headline') or itm.get('topHeadline'),
                        'popularity': itm.get('popularity') or itm.get('popularity_score'),
                        'metadata': itm.get('metadata') or itm.get('meta') or {},
                        'featured': itm.get('featured') or itm.get('is_featured')
                    })
            except Exception:
                flags = {'is_featured': False, 'is_breaking': False, 'priority_score': 0}

            # Debug log for flag resolution
            try:
                if RSS_VERBOSE:
                    structured_log('debug', 'RSS_FLAG_RESULT', title=title, featured=flags.get('is_featured'), breaking=flags.get('is_breaking'), priority_score=flags.get('priority_score'), source=source_name)
            except Exception:
                if RSS_VERBOSE:
                    logger.debug('RSS_FLAG_RESULT %s %s %s', flags.get('is_featured'), flags.get('is_breaking'), flags.get('priority_score'))

            # Prepare defaults
            # Resolve final category used for persistence
            category = category_obj
            try:
                if category is None:
                    # Log a warning and use fallback if available
                    try:
                        if RSS_VERBOSE:
                            structured_log('debug', 'RSS_CATEGORY_FALLBACK', title=title, url=url)
                    except Exception:
                        logger.debug('RSS_CATEGORY_FALLBACK: missing category for %s %s', title, url)
                    category = fallback_category
                else:
                    try:
                        if RSS_VERBOSE:
                            structured_log('debug', 'RSS_CATEGORY_RESOLVED', title=title, url=url, category=getattr(category, 'slug', None))
                    except Exception:
                        if RSS_VERBOSE:
                            logger.debug('RSS_CATEGORY_RESOLVED: %s -> %s', title, getattr(category, 'slug', None))
            except Exception:
                category = category or None

            defaults = {
                'title': title,
                'content': content,
                'summary': description[:1000],
                'thumbnail_url': thumbnail,
                'thumbnail_source': thumb_source or '',
                'source_url': url,
                'source_name': source_name,
                'provider': persisted_provider,
                'url_hash': url_hash,
                'status': Article.StatusChoice.PUBLISHED,
                'published_at': published_at or _timezone.now(),
                'category': category,
                'language': itm.get('language') or 'en',
            }
            # mark regional when requested or when source includes state info
            try:
                defaults['is_regional'] = bool(mark_regional or itm.get('_state') or itm.get('is_regional'))
            except Exception:
                defaults['is_regional'] = bool(mark_regional)

            # --- Location enrichment: prefer explicit item fields, otherwise infer using mapping helper
            try:
                state_val = itm.get('_state') or None
                district_val = itm.get('_district') or None
                location_tags_val = itm.get('location_tags') or []
                if not state_val and not district_val:
                    try:
                        from apps.articles.location_infer import infer_article_location
                        inferred = infer_article_location(title, description, source_name)
                        if inferred:
                            state_val = state_val or inferred.get('state')
                            district_val = district_val or inferred.get('district')
                            if inferred.get('location_tags'):
                                location_tags_val = list(dict.fromkeys(location_tags_val + inferred.get('location_tags')))
                    except Exception:
                        pass
                # (debug logging removed)
                # Persist into defaults (Article fields)
                if state_val:
                    defaults['state'] = state_val
                if district_val:
                    defaults['district'] = district_val
                if location_tags_val:
                    defaults['location_tags'] = location_tags_val
            except Exception:
                pass
            # Apply flags (defaults; may be merged with existing values during update)
            defaults['is_featured'] = flags.get('is_featured', False)
            defaults['is_breaking'] = flags.get('is_breaking', False)
            defaults['priority_score'] = flags.get('priority_score', 0)

            # Ensure we have a slug for the Article model (slug is required/unique)
            base_slug = slugify(title)[:480] or 'article'
            # Append short url_hash suffix to make slug deterministic and collision-resistant
            try:
                suffix = (url_hash or '')[:8]
            except Exception:
                import hashlib as _hashlib
                suffix = _hashlib.sha256((url or '').encode('utf-8')).hexdigest()[:8]
            slug = f"{base_slug}-{suffix}"[:520]
            # Ensure uniqueness in-memory; if clash, append numeric counter
            counter = 1
            while slug in existing_slugs:
                slug = f"{base_slug}-{suffix}-{counter}"[:520]
                counter += 1
            existing_slugs.add(slug)
            defaults['slug'] = slug

            # Persist idempotently using url_hash as the dedupe key
            try:
                # Log whether an existing article already exists (best-effort) then update_or_create
                try:
                    existing = existing_map.get(url_hash)
                    try:
                        if RSS_VERBOSE:
                            structured_log('debug', 'RSS_DUPLICATE_CHECK', exists=bool(existing), article_id=str(existing.id) if existing else None)
                    except Exception:
                        if RSS_VERBOSE:
                            logger.debug('RSS_DUPLICATE_CHECK exists=%s article_id=%s', bool(existing), str(existing.id) if existing else None)
                except Exception:
                    existing = None

                # If category is still None, attempt safer fallbacks instead of aborting the whole batch
                if category is None:
                    resolved_slug = None
                    resolved_category = None
                    fallback_used = False
                    try:
                        # a) Try source -> category mapping from settings (optional)
                        from django.conf import settings as _dj_settings
                        scm = getattr(_dj_settings, 'RSS_SOURCE_CATEGORY_MAP', {}) or {}
                        key = (persisted_provider or source_name or '').lower()
                        mapped = scm.get(key) or scm.get(source_name.lower() if source_name else None)
                        if mapped:
                            resolved_slug = mapped
                            try:
                                from apps.categories.models import Category
                                resolved_category = Category.objects.filter(slug=resolved_slug).first()
                            except Exception:
                                resolved_category = None

                        # b) Try text-based inference using existing helper
                        if resolved_category is None:
                            try:
                                from apps.articles.persistence.category_resolution import resolve_item_category_slug
                                inferred_slug = resolve_item_category_slug(title=title, source_name=source_name, feed_name=itm.get('_source'), url=url)
                                resolved_slug = resolved_slug or inferred_slug
                                if inferred_slug:
                                    try:
                                        from apps.categories.models import Category
                                        resolved_category = Category.objects.filter(slug=inferred_slug).first()
                                    except Exception:
                                        resolved_category = None
                            except Exception:
                                resolved_category = None

                        # c) Fallback to precomputed fallback_category (ensures 'general' at least)
                        if resolved_category is None and fallback_category is not None:
                            resolved_category = fallback_category
                            fallback_used = True

                        # Use resolved_category if found
                        if resolved_category is not None:
                            category = resolved_category

                        # (debug logging removed)

                    except Exception:
                        # Ensure we never raise a fatal error per requirements; mark as failed and continue gracefully
                        try:
                            structured_log('warning', 'CATEGORY_RESOLVE_EXCEPTION', title=title, source=source_name)
                        except Exception:
                            logger.warning('CATEGORY_RESOLVE_EXCEPTION %s', title)
                        resolved_category = None

                # Per-item DB transaction and robust error handling for DB connection issues
                try:
                    from django.db import DatabaseError, OperationalError, InterfaceError
                except Exception:
                    # Fallback names if import path differs
                    from django.db.utils import DatabaseError, OperationalError
                    InterfaceError = OperationalError

                try:
                    # Use preloaded existing_map to avoid locking and N+1 queries
                    existing_locked = existing_map.get(url_hash)

                    # Merge flags defensively
                    if existing_locked:
                        merged_featured = bool(existing_locked.is_featured) or bool(flags.get('is_featured', False))
                        merged_breaking = bool(existing_locked.is_breaking) or bool(flags.get('is_breaking', False))
                        merged_priority = max(getattr(existing_locked, 'priority_score', 0) or 0, flags.get('priority_score', 0) or 0)

                        # Candidate updates (use DB column names for FK)
                        candidates = {
                            'title': defaults.get('title'),
                            'content': defaults.get('content'),
                            'summary': defaults.get('summary'),
                            'thumbnail_url': defaults.get('thumbnail_url'),
                            'thumbnail_source': defaults.get('thumbnail_source'),
                            'source_url': defaults.get('source_url'),
                            'source_name': defaults.get('source_name'),
                            'provider': defaults.get('provider'),
                            'status': defaults.get('status'),
                            'published_at': defaults.get('published_at'),
                            'category_id': (defaults.get('category').id if defaults.get('category') else None),
                            'language': defaults.get('language'),
                            'is_regional': defaults.get('is_regional'),
                            # Location fields: allow enrichment to be persisted on updates
                                    'state': defaults.get('state'),
                                    'district': defaults.get('district'),
                                    'location_tags': normalize_location_tags(defaults.get('location_tags')),
                            'is_featured': merged_featured,
                            'is_breaking': merged_breaking,
                            'priority_score': merged_priority,
                        }

                        # Compute minimal changed_fields to avoid unnecessary writes and signal firing
                        changed_fields = {}
                        for field, new_val in candidates.items():
                            try:
                                if field == 'category_id':
                                    existing_val = getattr(existing_locked, 'category_id', None)
                                else:
                                    existing_val = getattr(existing_locked, field, None)
                            except Exception:
                                existing_val = None

                            # Normalize datetimes/None/empty string comparisons
                            if isinstance(existing_val, (str, int, float)) or existing_val is None:
                                different = existing_val != new_val
                            else:
                                # For datetimes and other objects, compare string form
                                try:
                                    different = str(existing_val) != str(new_val)
                                except Exception:
                                    different = existing_val != new_val

                            # Special rule: do not overwrite a non-empty thumbnail with empty value
                            if field == 'thumbnail_url':
                                if not new_val and existing_val:
                                    different = False
                                # NEVER overwrite a valid existing thumbnail with a fallback
                                try:
                                    if thumb_source == 'fallback' and existing_val:
                                        different = False
                                except Exception:
                                    pass

                            # Also for thumbnail_source, avoid clobbering when new source is 'fallback' and existing thumbnail exists
                            if field == 'thumbnail_source':
                                try:
                                    if new_val == 'fallback' and getattr(existing_locked, 'thumbnail_url', None):
                                        different = False
                                except Exception:
                                    pass

                            if different:
                                changed_fields[field] = new_val

                        if changed_fields:
                            # Apply changes to in-memory object and stage for bulk_update
                            for f, v in changed_fields.items():
                                if f == 'category_id':
                                    try:
                                        existing_locked.category_id = v
                                    except Exception:
                                        pass
                                else:
                                    try:
                                        setattr(existing_locked, f, v)
                                    except Exception:
                                        pass
                            to_update.append(existing_locked)
                            updated_count += 1
                        else:
                            skipped += 1
                    else:
                        # Create new article instance (not saved yet) and stage for bulk_create
                        # `defaults['slug']` already prepared above using in-memory slug cache
                        # Ensure location_tags default is always a list (never None)
                        defaults['location_tags'] = normalize_location_tags(defaults.get('location_tags'))
                        inst = Article(**defaults)
                        to_create.append(inst)
                        create_url_hashes.append(url_hash)
                        created_count += 1

                    # update in-memory map to prevent duplicate creates in same batch
                    try:
                        if url_hash and (existing_locked or to_create):
                            existing_map[url_hash] = existing_locked or to_create[-1]
                    except Exception:
                        pass

                    fetched += 1
                    try:
                        if RSS_VERBOSE:
                            structured_log('debug', 'ARTICLE_PIPELINE', provider=source_name, title=title, url=url, category=getattr(category_obj, 'slug', None))
                    except Exception:
                        if RSS_VERBOSE:
                            logger.debug('ARTICLE_PIPELINE: processed url=%s', url)
                except (InterfaceError, OperationalError, DatabaseError) as db_exc:
                    # DB interface error for this item; do not perform per-item connection checks here
                    # (we rely on initial connection init and batch-ready checks outside the per-item loop)
                    try:
                        structured_log('warning', 'RSS_DB_RECONNECT', title=title, error=str(db_exc))
                    except Exception:
                        logger.warning('RSS_DB_RECONNECT %s', str(db_exc))
                    failed += 1
                    try:
                        structured_log('error', 'RSS_DB_INTERFACE_ERROR', title=title, error=str(db_exc))
                    except Exception:
                        logger.exception('DB interface error while saving article: %s', db_exc)
                    continue

                # Log thumbnail discovery/source when available
                try:
                    final_thumb = defaults.get('thumbnail_url') or getattr(existing_locked, 'thumbnail_url', '')
                    if final_thumb:
                        try:
                            if RSS_VERBOSE:
                                structured_log('debug', 'RSS_THUMBNAIL_FOUND', title=title, thumbnail=final_thumb)
                        except Exception:
                            if RSS_VERBOSE:
                                logger.debug('RSS_THUMBNAIL_FOUND %s %s', title, final_thumb)
                        if thumb_source:
                            try:
                                if RSS_VERBOSE:
                                    structured_log('debug', 'RSS_THUMBNAIL_SOURCE', source=thumb_source)
                            except Exception:
                                if RSS_VERBOSE:
                                    logger.debug('RSS_THUMBNAIL_SOURCE %s', thumb_source)
                except Exception:
                    pass

                try:
                    if RSS_VERBOSE:
                        structured_log('debug', 'ARTICLE_FLAGS', title=title, featured=defaults.get('is_featured'), breaking=defaults.get('is_breaking'))
                except Exception:
                    pass

                try:
                    if RSS_VERBOSE:
                        structured_log('debug', 'RSS_DB_ITEM_PROCESSED', title=title, source=source_name)
                except Exception:
                    if RSS_VERBOSE:
                        try:
                            logger.debug('RSS_DB_ITEM_PROCESSED %s', title)
                        except Exception:
                            pass

                # Compact progress logging every 25 processed items
                try:
                    if processed % 25 == 0:
                        structured_log('debug', 'RSS_PROGRESS', processed=processed, created=created_count, updated=updated_count, failed=failed)
                except Exception:
                    pass

            except IntegrityError as exc:
                # Unique constraint or other DB integrity problem
                failed += 1
                logger.exception('Article persistence IntegrityError for url: %s', url)
            except Exception as exc:
                failed += 1
                logger.exception('Article persistence failed for url: %s', url)

        except Exception:
            failed += 1
            logger.exception('Unexpected error while processing normalized item')
            continue

    # Perform staged bulk DB writes using a single PostgreSQL UPSERT path (batched)
    try:
        db_write_start = _time.monotonic()
        CHUNK = int(getattr(settings, 'RSS_BULK_CHUNK', 200) or 200)

        # Introspect Article model to build a complete list of concrete DB columns
        from django.db import models as _dj_models
        import uuid as _uuid

        concrete_fields = [f for f in Article._meta.get_fields() if getattr(f, 'concrete', False) and not getattr(f, 'many_to_many', False)]
        cols = [getattr(f, 'column', getattr(f, 'attname', f.name)) for f in concrete_fields]

        def get_safe_field_default(field):
            try:
                if getattr(field, 'has_default', lambda: False)():
                    d = field.default
                    return d() if callable(d) else d
            except Exception:
                pass
            itype = getattr(field, 'get_internal_type', lambda: '')()
            if itype in ('CharField', 'TextField', 'SlugField', 'URLField', 'EmailField'):
                return ''
            if itype in ('BooleanField', 'NullBooleanField'):
                return False
            if itype in ('IntegerField', 'BigIntegerField', 'SmallIntegerField', 'PositiveIntegerField', 'PositiveSmallIntegerField', 'AutoField'):
                return 0
            if itype in ('FloatField', 'DecimalField'):
                return 0.0
            if itype in ('DateTimeField', 'DateField', 'TimeField'):
                try:
                    return _timezone.now()
                except Exception:
                    return None
            if itype in ('JSONField',):
                return {}
            if itype in ('UUIDField',):
                return _uuid.uuid4()
            # ForeignKey / relation: prefer None when nullable, otherwise None (best-effort)
            if getattr(field, 'is_relation', False):
                return None
            return None

        def _obj_to_row(obj):
            vals = []
            for f in concrete_fields:
                col = getattr(f, 'column', getattr(f, 'attname', f.name))
                # attname resolves FK to <field>_id for relations
                attr = getattr(f, 'attname', f.name)
                try:
                    v = getattr(obj, attr)
                except Exception:
                    try:
                        v = getattr(obj, f.name)
                    except Exception:
                        v = None

                # If relation object provided, extract its PK
                try:
                    if getattr(v, 'pk', None) is not None:
                        v = getattr(v, 'pk')
                except Exception:
                    pass

                # Provide safe defaults for non-nullable/required DB columns
                if v is None and not getattr(f, 'null', False) and not (getattr(f, 'has_default', lambda: False)() if hasattr(f, 'has_default') else False):
                    v = get_safe_field_default(f)

                vals.append(v)
            return vals

        # prepare created instances
        rows = []
        for inst in to_create:
            # ensure id present for UUID PKs
            try:
                pk_field = Article._meta.pk
                if getattr(pk_field, 'get_internal_type', lambda: '')() in ('UUIDField',) and not getattr(inst, pk_field.attname, None):
                    inst.id = _uuid.uuid4()
            except Exception:
                pass
            # Defensive normalization: ensure JSONField `location_tags` is never None
            try:
                if getattr(inst, 'location_tags', None) is None:
                    inst.location_tags = []
                else:
                    inst.location_tags = normalize_location_tags(getattr(inst, 'location_tags'))
            except Exception:
                try:
                    inst.location_tags = []
                except Exception:
                    pass
            rows.append(_obj_to_row(inst))

        # prepare updated instances (existing objects mutated in-memory)
        for inst in to_update:
            # Defensive normalization for updated instances too
            try:
                if getattr(inst, 'location_tags', None) is None:
                    inst.location_tags = []
                else:
                    inst.location_tags = normalize_location_tags(getattr(inst, 'location_tags'))
            except Exception:
                try:
                    inst.location_tags = []
                except Exception:
                    pass
            rows.append(_obj_to_row(inst))

        # If no rows to write, skip DB work
        if rows:
            try:
                # suppress post_save/post_delete receivers to avoid per-row cache invalidation
                from django.db.models.signals import post_save, post_delete
                try:
                    from apps.articles import signals as article_signals
                except Exception:
                    article_signals = None

                # Use centralized helpers in apps.articles.signals to disable/enable
                # receivers in a safe, idempotent way. Also begin batch-mode cache
                # invalidation so we can flush once after the entire upsert.
                try:
                    from apps.articles import signals as article_signals
                except Exception:
                    article_signals = None
                try:
                    from apps.articles import feed_cache as article_feed_cache
                except Exception:
                    article_feed_cache = None

                try:
                    if article_feed_cache:
                        article_feed_cache.begin_batch_invalidation()
                except Exception:
                    pass

                try:
                    if article_signals and hasattr(article_signals, 'disable_article_signals'):
                        article_signals.disable_article_signals()
                    else:
                        # Fallback to best-effort disconnect if helpers missing
                        try:
                            if article_signals and hasattr(article_signals, 'article_post_save'):
                                post_save.disconnect(receiver=article_signals.article_post_save, sender=Article)
                        except Exception:
                            pass
                        try:
                            if article_signals and hasattr(article_signals, 'article_post_delete'):
                                post_delete.disconnect(receiver=article_signals.article_post_delete, sender=Article)
                        except Exception:
                            pass
                except Exception:
                    pass
                try:
                    # Batch-ready marker (DB connection should have been initialized once at task start)
                    try:
                        structured_log('info', 'RSS_DB_CONNECTION_BATCH_READY')
                    except Exception:
                        logger.info('RSS_DB_CONNECTION_BATCH_READY')
                except Exception:
                    logger.info('RSS_DB_CONNECTION_BATCH_READY')

                if not db_connection_initialized:
                    raise RuntimeError('direct RSS persistence uses transactional save fallback')

                # Prefer Django ORM bulk_create with update_conflicts (Django 4.3+)
                from django.db import connection

                # db_prepare: time spent preparing DB structures before native upsert
                try:
                    t_before_db_prepare = _time.monotonic()
                    prof['db_prepare'] = t_before_db_prepare - db_write_start
                    structured_log('info', 'RSS_STAGE_DURATION', stage='db_prepare', duration=prof['db_prepare'])
                except Exception:
                    logger.info('RSS_STAGE_DURATION db_prepare %s', (_time.monotonic() - db_write_start))

                # Build list of model field names to update on conflict
                update_field_names = [f.name for f in concrete_fields if getattr(f, 'column', getattr(f, 'attname', f.name)) not in ('id', 'url_hash', 'created_at')]

                # Log DB driver info (psycopg3 preferred). Avoid importing psycopg2.
                try:
                    import psycopg as _psycopg3
                    psy_ver = getattr(_psycopg3, '__version__', None)
                except Exception:
                    psy_ver = None
                try:
                    structured_log('debug', 'RSS_DB_DRIVER', driver='django', backend=connection.vendor, psycopg_version=psy_ver)
                except Exception:
                    logger.debug('RSS_DB_DRIVER %s %s', connection.vendor, psy_ver)

                # Combine creates and updates into a single upsert using bulk_create(update_conflicts=True)
                try:
                    structured_log('info', 'LIVE_NEWS_DB_ENTER', to_create=len(to_create), to_update=len(to_update))
                except Exception:
                    pass
                all_instances = list(to_create) + list(to_update)
                total = len(all_instances)

                # Emit entry marker and start native upsert timer
                try:
                    structured_log('info', 'RSS_NATIVE_UPSERT_ENTER', total=total)
                except Exception:
                    logger.info('RSS_NATIVE_UPSERT_ENTER %s', total)

                # start native upsert timer immediately before performing DB calls
                t_native_upsert_start = _time.monotonic()

                for i in range(0, total, CHUNK):
                    batch = all_instances[i:i+CHUNK]
                    chunk_index = (i // CHUNK) + 1
                    sql_mode = 'django_bulk_create_upsert'

                    # Loop marker
                    try:
                        structured_log('info', 'RSS_NATIVE_UPSERT_LOOP', chunk_index=chunk_index, rows=len(batch), chunk_size=CHUNK)
                    except Exception:
                        logger.info('RSS_NATIVE_UPSERT_LOOP %s %s', chunk_index, len(batch))

                    # Measure DB call only
                    t_query_start = _time.monotonic()

                    # Default to native mode; announce mode before DB call so logs show intent
                    try:
                        structured_log('info', 'RSS_UPSERT_MODE', mode='native')
                    except Exception:
                        logger.info('RSS_UPSERT_MODE native')

                    # Mark DB call about to happen
                    try:
                        structured_log('info', 'RSS_NATIVE_UPSERT_DB_CALL', chunk_index=chunk_index, rows=len(batch), sql_mode=sql_mode)
                    except Exception:
                        logger.info('RSS_NATIVE_UPSERT_DB_CALL %s %s', chunk_index, len(batch))

                    # Attempt ORM bulk_create upsert (Django 4.3+)
                    try:
                        structured_log('info', 'LIVE_NEWS_DB_CALL', chunk_index=chunk_index, rows=len(batch), sql_mode=sql_mode)
                    except Exception:
                        pass
                    from django.db import transaction
                    try:
                        with transaction.atomic():
                            Article.objects.bulk_create(batch, batch_size=len(batch), update_conflicts=True, update_fields=update_field_names, unique_fields=['url_hash'])
                        # successful native DB call — emit immediate after-call markers and metrics
                        t_query_end = _time.monotonic()
                        batch_db_dur = t_query_end - t_query_start
                        try:
                            structured_log('info', 'LIVE_NEWS_DB_SUCCESS', chunk_index=chunk_index, rows=len(batch), duration=batch_db_dur, sql_mode=sql_mode)
                        except Exception:
                            pass
                        rows_per_sec = (len(batch) / batch_db_dur) if batch_db_dur > 0 else None
                        try:
                            structured_log('info', 'RSS_NATIVE_UPSERT_AFTER_DB', chunk_index=chunk_index, rows=len(batch), duration=batch_db_dur, sql_mode=sql_mode)
                            structured_log('info', 'RSS_BULK_UPSERT_NATIVE_SUCCESS', rows=len(batch), duration=batch_db_dur, chunk_size=CHUNK)
                            structured_log('info', 'RSS_NATIVE_UPSERT_BATCH', chunk_index=chunk_index, chunk_size=CHUNK, rows=len(batch), duration=batch_db_dur, rows_per_sec=rows_per_sec)
                            structured_log('info', 'RSS_UPSERT_QUERY_DURATION', chunk=chunk_index, duration=batch_db_dur, rows=len(batch))
                        except Exception:
                            logger.info('RSS_NATIVE_UPSERT_BATCH %s %s', chunk_index, batch_db_dur)
                            logger.info('RSS_UPSERT_QUERY_DURATION %s %s', chunk_index, batch_db_dur)
                    except TypeError:
                        # Older Django: bulk_create doesn't accept update_conflicts — fall back to cursor-based upsert
                        sql_mode = 'cursor_upsert'
                        try:
                            structured_log('info', 'RSS_UPSERT_MODE', mode='cursor')
                        except Exception:
                            logger.info('RSS_UPSERT_MODE cursor')
                        try:
                            # Build minimal INSERT ... ON CONFLICT generated from cols
                            quote_name = connection.ops.quote_name
                            table = quote_name(Article._meta.db_table)
                            set_cols = [getattr(f, 'column', getattr(f, 'attname', f.name)) for f in concrete_fields if getattr(f, 'column', getattr(f, 'attname', f.name)) not in ('id', 'url_hash', 'created_at')]
                            quoted_cols = [quote_name(column) for column in cols]
                            quoted_set_cols = [quote_name(column) for column in set_cols]
                            # All identifiers come from Django model metadata and are backend-quoted.
                            insert_sql = f"INSERT INTO {table} ({', '.join(quoted_cols)}) VALUES %s ON CONFLICT ({quote_name('url_hash')}) DO UPDATE SET " + ', '.join([f"{column}=EXCLUDED.{column}" for column in quoted_set_cols])  # nosec B608
                            compare_cols = [c for c in cols if c not in ('id', 'url_hash', 'created_at')]
                            where_clause = ' OR '.join([f"{table}.{quote_name(column)} IS DISTINCT FROM EXCLUDED.{quote_name(column)}" for column in compare_cols])
                            insert_sql = insert_sql + f" WHERE {where_clause}"

                            from django.db import transaction
                            with transaction.atomic():
                                with connection.cursor() as cur:
                                    placeholders = '(' + ','.join(['%s'] * len(cols)) + ')'
                                    for obj in batch:
                                        row = _obj_to_row(obj)
                                        cur.execute(insert_sql.replace('%s', placeholders), row)
                            t_query_end = _time.monotonic()
                            batch_db_dur = t_query_end - t_query_start
                            try:
                                structured_log('info', 'RSS_NATIVE_UPSERT_AFTER_DB', chunk_index=chunk_index, rows=len(batch), duration=batch_db_dur, sql_mode=sql_mode)
                                structured_log('info', 'RSS_NATIVE_UPSERT_BATCH', chunk_index=chunk_index, chunk_size=CHUNK, rows=len(batch), duration=batch_db_dur)
                                structured_log('info', 'RSS_UPSERT_QUERY_DURATION', chunk=chunk_index, duration=batch_db_dur, rows=len(batch))
                            except Exception:
                                logger.info('RSS_NATIVE_UPSERT_BATCH %s %s', chunk_index, batch_db_dur)
                                logger.info('RSS_UPSERT_QUERY_DURATION %s %s', chunk_index, batch_db_dur)
                        except Exception as exc:
                            t_query_end = _time.monotonic()
                            batch_db_dur = t_query_end - t_query_start
                            tb = _traceback.format_exc()
                            try:
                                structured_log('error', 'RSS_BULK_UPSERT_ERROR', exception_class=exc.__class__.__name__, exception_message=str(exc), traceback=tb, batch_size=total, chunk_size=CHUNK, created_count=created_count, updated_count=updated_count)
                            except Exception:
                                logger.exception('RSS_BULK_UPSERT_ERROR %s', exc)
                            try:
                                structured_log('error', 'RSS_UPSERT_BATCH_FAILED', chunk_size=CHUNK, row_count=len(batch), duration=batch_db_dur, sql_mode=sql_mode)
                            except Exception:
                                logger.error('RSS_UPSERT_BATCH_FAILED %s %s', CHUNK, len(batch))
                            try:
                                structured_log('error', 'LIVE_NEWS_DB_FAILED', chunk_index=chunk_index, rows=len(batch), exception_class=exc.__class__.__name__, message=str(exc))
                            except Exception:
                                pass
                            raise
                    except Exception as exc:
                        t_query_end = _time.monotonic()
                        batch_db_dur = t_query_end - t_query_start
                        tb = _traceback.format_exc()
                        try:
                            structured_log('error', 'RSS_BULK_UPSERT_ERROR', exception_class=exc.__class__.__name__, exception_message=str(exc), traceback=tb, batch_size=total, chunk_size=CHUNK, created_count=created_count, updated_count=updated_count)
                        except Exception:
                            logger.exception('RSS_BULK_UPSERT_ERROR %s', exc)
                        try:
                            structured_log('error', 'RSS_UPSERT_BATCH_FAILED', chunk_size=CHUNK, row_count=len(batch), duration=batch_db_dur, sql_mode=sql_mode)
                        except Exception:
                            logger.error('RSS_UPSERT_BATCH_FAILED %s %s', CHUNK, len(batch))
                        raise

                    # compute native upsert wall time (covers only DB calls)
                    try:
                        t_native_upsert_end = _time.monotonic()
                        native_upsert_wall = t_native_upsert_end - t_native_upsert_start
                        try:
                            structured_log('info', 'RSS_STAGE_DURATION', stage='native_upsert_only', duration=native_upsert_wall)
                        except Exception:
                            logger.info('RSS_STAGE_DURATION native_upsert_only %s', native_upsert_wall)
                    except Exception:
                        pass
                # Flush any batched cache invalidations first, then reconnect signals
                try:
                    if article_feed_cache and hasattr(article_feed_cache, 'flush_batched_invalidations'):
                        t_flush_start = _time.monotonic()
                        article_feed_cache.flush_batched_invalidations()
                        t_flush_end = _time.monotonic()
                        try:
                            structured_log('info', 'RSS_STAGE_DURATION', stage='cache_flush', duration=(t_flush_end - t_flush_start))
                        except Exception:
                            logger.info('RSS_STAGE_DURATION cache_flush %s', (t_flush_end - t_flush_start))
                except Exception:
                    pass
                try:
                    if article_signals and hasattr(article_signals, 'enable_article_signals'):
                        article_signals.enable_article_signals()
                    else:
                        try:
                            if article_signals and hasattr(article_signals, 'article_post_save'):
                                post_save.connect(article_signals.article_post_save, sender=Article)
                        except Exception:
                            pass
                        try:
                            if article_signals and hasattr(article_signals, 'article_post_delete'):
                                post_delete.connect(article_signals.article_post_delete, sender=Article)
                        except Exception:
                            pass
                except Exception:
                    pass
            except Exception:
                # Capture full traceback and emit structured error for bulk upsert
                try:
                    tb = _traceback.format_exc()
                except Exception:
                    tb = 'traceback_unavailable'
                try:
                    structured_log('error', 'RSS_BULK_UPSERT_ERROR', exception_class=Exception.__name__, exception_message=str(tb), traceback=tb, batch_size=(len(rows) if 'rows' in locals() else None), chunk_size=CHUNK, created_count=created_count, updated_count=updated_count)
                except Exception:
                    logger.exception('RSS_BULK_UPSERT_ERROR')
                # Also log full exception to regular logger (preserves stack trace)
                logger.exception('Bulk upsert failed; falling back to per-object save')
                # Fallback: perform per-object saves with signals disabled and batch invalidation
                try:
                    try:
                        if article_signals and hasattr(article_signals, 'disable_article_signals'):
                            article_signals.disable_article_signals()
                        else:
                            try:
                                if article_signals and hasattr(article_signals, 'article_post_save'):
                                    post_save.disconnect(receiver=article_signals.article_post_save, sender=Article)
                            except Exception:
                                pass
                            try:
                                if article_signals and hasattr(article_signals, 'article_post_delete'):
                                    post_delete.disconnect(receiver=article_signals.article_post_delete, sender=Article)
                            except Exception:
                                pass
                    except Exception:
                        pass
                    try:
                        if article_feed_cache and hasattr(article_feed_cache, 'begin_batch_invalidation'):
                            article_feed_cache.begin_batch_invalidation()
                    except Exception:
                        pass

                    try:
                        structured_log('info', 'RSS_UPSERT_MODE', mode='fallback')
                    except Exception:
                        logger.info('RSS_UPSERT_MODE fallback')
                    try:
                        structured_log('warning', 'RSS_FALLBACK_SAVE_START', to_create=len(to_create), to_update=len(to_update))
                    except Exception:
                        logger.warning('RSS_FALLBACK_SAVE_START')

                    from django.db import transaction
                    with transaction.atomic():
                        for obj in to_create:
                            try:
                                if getattr(obj, 'location_tags', None) is None:
                                    obj.location_tags = []
                                else:
                                    obj.location_tags = normalize_location_tags(getattr(obj, 'location_tags'))
                            except Exception:
                                obj.location_tags = []
                            obj.save()
                        for obj in to_update:
                            try:
                                if getattr(obj, 'location_tags', None) is None:
                                    obj.location_tags = []
                                else:
                                    obj.location_tags = normalize_location_tags(getattr(obj, 'location_tags'))
                            except Exception:
                                obj.location_tags = []
                            obj.save()

                    try:
                        structured_log('info', 'RSS_FALLBACK_SAVE_COMPLETE', created=len(to_create), updated=len(to_update))
                    except Exception:
                        logger.info('RSS_FALLBACK_SAVE_COMPLETE')
                finally:
                    try:
                        if article_feed_cache and hasattr(article_feed_cache, 'flush_batched_invalidations'):
                            article_feed_cache.flush_batched_invalidations()
                    except Exception:
                        pass
                    try:
                        if article_signals and hasattr(article_signals, 'enable_article_signals'):
                            article_signals.enable_article_signals()
                    except Exception:
                        pass

        # Prefer to report the native upsert wall time when available (measures only bulk_create/update)
        try:
            prof['db_write'] = native_upsert_wall
        except Exception:
            prof['db_write'] = _time.monotonic() - db_write_start
        try:
            structured_log('info', 'RSS_STAGE_DURATION', stage='bulk_upsert', duration=prof['db_write'])
        except Exception:
            logger.info('RSS_STAGE_DURATION bulk_upsert %s', prof['db_write'])
    except Exception:
        # If staging/bulk failed, proceed to return counts we accumulated
        logger.exception('Bulk upsert stage failed')

    # Log thumbnail collection time and overall processing time
    try:
        structured_log('info', 'RSS_STAGE_DURATION', stage='thumbnail', duration=prof.get('thumbnail', 0.0))
    except Exception:
        logger.info('RSS_STAGE_DURATION thumbnail %s', prof.get('thumbnail', 0.0))

    try:
        prof['processing'] = _time.monotonic() - prof['start']
        structured_log('info', 'RSS_STAGE_DURATION', stage='total', duration=prof['processing'])
    except Exception:
        logger.info('RSS_STAGE_DURATION total %s', _time.monotonic() - prof['start'])

    try:
        structured_log('info', 'LIVE_NEWS_PERSIST_COMPLETE', fetched=fetched, skipped=skipped, failed=failed, created=created_count, updated=updated_count)
    except Exception:
        pass
    return fetched, skipped, failed, created_count, updated_count
