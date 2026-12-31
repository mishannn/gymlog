from django.urls import path

from . import views

# OAuth/OIDC JSON, discovery and redirect endpoints are Django Ninja
# operations in apps.api.api. Only the server-rendered consent page remains a
# regular Django view.
urlpatterns = [
    path("consent", views.consent_page, name="oauth_consent"),
]
