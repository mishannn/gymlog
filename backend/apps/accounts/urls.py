from django.urls import path, re_path

from . import views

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
    path("api/auth/get-session", views.api_get_session, name="api_auth_get_session"),
    path("api/auth/sign-up/email", views.api_sign_up_email, name="api_auth_sign_up_email"),
    path("api/auth/sign-in/email", views.api_sign_in_email, name="api_auth_sign_in_email"),
    path("api/auth/sign-out", views.api_sign_out, name="api_auth_sign_out"),
    path("api/auth/change-password", views.api_change_password, name="api_auth_change_password"),
    path("api/auth/oauth2/register", views.api_oauth2_register, name="api_auth_oauth2_register"),
]
