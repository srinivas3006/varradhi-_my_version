from django.apps import AppConfig


class ArticlesConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.articles'

    def ready(self):
        # Import signals to register model hooks
        try:
            from . import signals  # noqa: F401
        except Exception:
            pass
