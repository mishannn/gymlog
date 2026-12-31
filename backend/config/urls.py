from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("apps.web.urls")),
    path("", include("apps.accounts.urls")),
    path("", include("apps.oauth.urls")),
    path("", include("apps.sync_api.urls")),
    path("", include("apps.catalog_api.urls")),
    path("", include("apps.mcp_api.urls")),
]
