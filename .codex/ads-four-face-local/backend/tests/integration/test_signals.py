import pytest


@pytest.mark.django_db
def test_article_signals_invalidate_cache(monkeypatch):
    from apps.articles.models import Article
    from apps.categories.models import Category

    calls = {}

    # Patch feed_cache.invalidate_for_article to record calls
    def fake_invalidate(article):
        calls['invalidated'] = str(article.id)

    monkeypatch.setattr('apps.articles.feed_cache.invalidate_for_article', fake_invalidate, raising=False)

    cat = Category.objects.create(name='Sig Cat', slug='sig-cat')
    a = Article.objects.create(title='Signaled', slug='sig-1', content='x', category=cat)
    assert calls.get('invalidated') == str(a.id)


@pytest.mark.django_db
def test_newsvideo_signals_invalidate_video_feed(monkeypatch):
    from apps.articles.models import NewsVideo

    called = {'video_feed': 0}

    def fake_invalidate_video():
        called['video_feed'] += 1

    monkeypatch.setattr('apps.articles.video_feed_cache.invalidate_video_feed', fake_invalidate_video, raising=False)
    monkeypatch.setattr('apps.articles.video_feed_cache.invalidate_shorts_feed', fake_invalidate_video, raising=False)

    nv = NewsVideo.objects.create(title='V', youtube_video_id='vid123', youtube_url='https://youtu.be/vid123')
    assert called['video_feed'] >= 1
    nv.delete()
    assert called['video_feed'] >= 2
