from prometheus_client import Counter, Histogram, Gauge

# HTTP metrics (django-prometheus provides many; these are app-specific)
API_REQUEST_LATENCY = Histogram(
    'incite_http_request_latency_seconds',
    'HTTP request latency',
    ['method', 'path', 'status_code'],
)

API_REQUESTS = Counter(
    'incite_http_requests_total',
    'Total HTTP requests processed',
    ['method', 'path', 'status_code'],
)

# Celery metrics
CELERY_TASK_DURATION = Histogram(
    'incite_celery_task_duration_seconds',
    'Duration of Celery tasks',
    ['task_name'],
)

CELERY_TASK_FAILURES = Counter(
    'incite_celery_task_failures_total',
    'Total Celery task failures',
    ['task_name'],
)

# Redis queue length gauge (labelled by queue name)
REDIS_QUEUE_LENGTH = Gauge(
    'incite_redis_queue_length',
    'Length of Redis-backed queues',
    ['queue'],
)

# External integrations
EXTERNAL_API_SUCCESS = Counter(
    'incite_external_api_success_total',
    'External API successes',
    ['integration'],
)

EXTERNAL_API_FAILURE = Counter(
    'incite_external_api_failure_total',
    'External API failures',
    ['integration'],
)

# Cache metrics
CACHE_HIT = Counter('incite_cache_hit_total', 'Cache hits', ['cache_name'])
CACHE_MISS = Counter('incite_cache_miss_total', 'Cache misses', ['cache_name'])

# Feed cache specific metrics
FEED_CACHE_HITS = Counter('incite_feed_cache_hits_total', 'Feed cache hits', ['region'])
FEED_CACHE_MISSES = Counter('incite_feed_cache_misses_total', 'Feed cache misses', ['region'])
FEED_CACHE_INVALIDATIONS = Counter('incite_feed_cache_invalidations_total', 'Feed cache invalidations', ['region'])

# Custom business counters
FETCH_EXTERNAL_NEWS = Counter('incite_fetch_external_news_total', 'Fetch external news calls')
FETCH_LIVE_NEWS = Counter('incite_fetch_live_news_total', 'Fetch live news calls')
TTS_GENERATIONS = Counter('incite_tts_generation_total', 'TTS generations')
RECOMMENDATION_IMPRESSIONS = Counter('incite_reco_impressions_total', 'Recommendation impressions')
RECOMMENDATION_CLICKS = Counter('incite_reco_clicks_total', 'Recommendation clicks')

# Regional ingestion metrics
REGIONAL_ARTICLES_INGESTED = Counter(
    'incite_regional_articles_ingested_total',
    'Regional articles ingested (RSS/partners)',
    ['state', 'source']
)

RSS_FETCH_FAILURES = Counter(
    'incite_rss_fetch_failures_total',
    'RSS feed fetch failures',
    ['source']
)

YOUTUBE_LIVE_INGESTED = Counter(
    'incite_youtube_live_ingested_total',
    'YouTube live videos ingested',
    ['channel']
)

# Retention / cleanup metrics
CLEANUP_RUNS = Counter('incite_cleanup_runs_total', 'Total retention cleanup runs')
RECORDS_DELETED = Counter('incite_records_deleted_total', 'Total records deleted by retention cleanup', ['model'])
CLEANUP_DURATION = Histogram('incite_cleanup_duration_seconds', 'Duration of retention cleanup runs')
RETENTION_RUNS = Counter('incite_analytics_retention_runs_total', 'Analytics/history retention runs', ['mode', 'status'])
RETENTION_DELETED = Counter('incite_analytics_retention_deleted_total', 'Committed analytics/history deletions', ['scope'])
RETENTION_DURATION = Histogram('incite_analytics_retention_duration_seconds', 'Analytics/history cleanup duration')

# OTP and SMS metrics
OTP_REQUESTS_TOTAL = Counter('incite_otp_requests_total', 'OTP send requests accepted', ['purpose'])
OTP_GENERATED_TOTAL = Counter('incite_otp_generated_total', 'OTPs generated', ['purpose'])
OTP_VERIFIED_TOTAL = Counter('incite_otp_verified_total', 'OTPs verified successfully', ['purpose'])
OTP_VERIFICATION_FAILED_TOTAL = Counter(
    'incite_otp_verification_failed_total',
    'OTP verification failures',
    ['purpose', 'reason'],
)
OTP_VERIFICATION_THROTTLED_TOTAL = Counter(
    'incite_verification_throttled_total',
    'OTP verification throttled events',
    ['scope'],
)
SMS_SENT_TOTAL = Counter('incite_sms_sent_total', 'SMS sends accepted by provider', ['provider'])
SMS_FAILED_TOTAL = Counter('incite_sms_failed_total', 'SMS send failures', ['provider'])
SMS_PROVIDER_FAILOVER_TOTAL = Counter(
    'incite_provider_failover_total',
    'SMS provider failover activations',
    ['from_provider', 'to_provider'],
)
SMS_DELIVERY_LATENCY = Histogram(
    'incite_sms_delivery_latency_seconds',
    'SMS provider delivery latency',
    ['provider'],
)
OTP_VERIFICATION_LATENCY = Histogram(
    'incite_otp_verification_latency_seconds',
    'OTP verification latency',
    ['purpose', 'outcome'],
)

def instrument_http_request(method, path, status, duration=None):
    API_REQUESTS.labels(method=method, path=path, status_code=str(status)).inc()
    if duration is not None:
        API_REQUEST_LATENCY.labels(method=method, path=path, status_code=str(status)).observe(duration)
