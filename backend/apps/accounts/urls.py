from django.urls import path, re_path

from . import views

# JSON auth endpoints are mounted through Django Ninja in apps.api.api.
# These are the server-rendered page routes only.
urlpatterns = [
    re_path(
        r"^admin/(?:panel|users|oauth-clients|csrf)(?:/.*)?$",
        views.legacy_admin_not_found,
        name="legacy_admin_not_found",
    ),
    path("sign-in", views.sign_in_page, name="sign_in"),
    path("register", views.register_page, name="register"),
    path("sign-out", views.sign_out_page, name="sign_out"),
    path("account", views.account_page, name="account"),
    path("account/password", views.account_password_page, name="account_password"),
    path("account/delete", views.account_delete_page, name="account_delete"),
]
