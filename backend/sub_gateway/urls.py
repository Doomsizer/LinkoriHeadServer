from django.urls import path
from django.views.generic import RedirectView

from .views import SubscriptionGatewayView, SubscriptionOpenAppView

urlpatterns = [
    path(
        "favicon.ico",
        RedirectView.as_view(url="https://linkori.org/icon.png", permanent=False),
        name="sub-favicon",
    ),
    path(
        "icon.png",
        RedirectView.as_view(url="https://linkori.org/icon.png", permanent=False),
        name="sub-icon",
    ),
    path(
        "<str:sub_token>/open/<str:app_name>",
        SubscriptionOpenAppView.as_view(),
        name="subscription-open-app",
    ),
    path(
        "<str:sub_token>/open/<str:app_name>/",
        SubscriptionOpenAppView.as_view(),
        name="subscription-open-app-slash",
    ),
    path("<str:sub_token>", SubscriptionGatewayView.as_view(), name="subscription-gateway"),
    path("<str:sub_token>/", SubscriptionGatewayView.as_view(), name="subscription-gateway-slash"),
]
