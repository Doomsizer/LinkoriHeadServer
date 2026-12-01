from django.urls import path

from .views import PublicServerStatsView

urlpatterns = [
    path("", PublicServerStatsView.as_view(), name="public-server-stats"),
]
