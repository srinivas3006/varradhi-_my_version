from django.urls import path

from .views import RandomQuoteView, QuoteDetailView

urlpatterns = [
    path('<uuid:quote_id>/', QuoteDetailView.as_view(), name='quote-detail'),
    path('random/', RandomQuoteView.as_view(), name='quote-random'),
]
