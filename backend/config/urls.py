from django.contrib import admin
from django.urls import include, path

from apps.api.api import api

urlpatterns = [
    path("admin/", admin.site.urls),
    # The home page must be matched before NinjaAPI's root ``api-root`` view.
    path("", include("apps.web.urls")),
    # Every JSON/HTTP API, OAuth discovery and MCP route is a Django Ninja
    # operation. Page routes (sign-in, account, consent) stay regular Django
    # views below.
    path("", api.urls),
    path("", include("apps.accounts.urls")),
    path("", include("apps.oauth.urls")),
]
