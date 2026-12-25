from ci.test_settings import *
import os,json
from pathlib import Path
LAB=Path(os.environ['AD_LAB_ROOT'])
assert not (BASE_DIR/'.env').exists()
assert DATABASES['default']['HOST']=='127.0.0.1'
assert str(DATABASES['default']['PORT'])=='15433'
assert DATABASES['default']['NAME']=='ads_four_face_acceptance'
DATABASES['default']['CONN_MAX_AGE']=0
DATABASES['default']['TEST']={'NAME':'test_ads_four_face_acceptance'}
SECRET_KEY=os.environ['DJANGO_SECRET_KEY']
SIMPLE_JWT['SIGNING_KEY']=SECRET_KEY
DEBUG=False
ALLOWED_HOSTS=['localhost','127.0.0.1','testserver','10.0.2.2']
MEDIA_ROOT=str(LAB/'media')
MEDIA_URL='https://localhost:18443/media/'
STATIC_ROOT=str(LAB/'static')
STATIC_URL='/static/'
STORAGES={'default':{'BACKEND':'django.core.files.storage.FileSystemStorage'},'staticfiles':{'BACKEND':'django.contrib.staticfiles.storage.StaticFilesStorage'}}
CACHES={'default':{'BACKEND':'django.core.cache.backends.locmem.LocMemCache','LOCATION':'isolated-ad-acceptance'}}
CELERY_BROKER_URL='memory://'
CELERY_RESULT_BACKEND='cache+memory://'
CELERY_TASK_ALWAYS_EAGER=True
AUTOMATIC_PUBLICATION_NOTIFICATIONS=False
ENABLE_NOTIFICATIONS=False
ENABLE_SEARCH=False
EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend'
AWS_ACCESS_KEY_ID=AWS_SECRET_ACCESS_KEY=AWS_STORAGE_BUCKET_NAME=''
NEWSAPI_KEY=GNEWS_API_KEY=YOUTUBE_API_KEY=''
AUTH_PASSWORD_VALIDATORS=[]
REST_FRAMEWORK={**REST_FRAMEWORK,'DEFAULT_THROTTLE_CLASSES':[]}
SECURE_PROXY_SSL_HEADER=None
SECURE_SSL_REDIRECT=False
CORS_ALLOWED_ORIGINS=['http://127.0.0.1:15173','http://localhost:15173']
CSRF_TRUSTED_ORIGINS=['https://localhost:18443','https://127.0.0.1:18443']
ROOT_URLCONF='config.urls'



# Original synthetic baseline: hourly4/daily20, unchanged commercial policy.
ADS_FREQUENCY_HOURLY_CAP=4
ADS_FREQUENCY_DAILY_CAP=20
