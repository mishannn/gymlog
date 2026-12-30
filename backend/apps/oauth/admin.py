from django.contrib import admin

from .models import OAuthClient, OAuthResource


@admin.register(OAuthClient)
class OAuthClientAdmin(admin.ModelAdmin):
    list_display = (
        "client_id",
        "name",
        "disabled",
        "skip_consent",
        "token_endpoint_auth_method",
        "client_discovery_id",
        "updated_at",
    )
    list_filter = ("disabled", "skip_consent", "application_type")
    search_fields = ("client_id", "name", "client_discovery_id")
    readonly_fields = ("created_at", "updated_at")


@admin.register(OAuthResource)
class OAuthResourceAdmin(admin.ModelAdmin):
    list_display = (
        "identifier",
        "name",
        "disabled",
        "policy_version",
        "updated_at",
    )
    list_filter = ("disabled",)
    search_fields = ("identifier", "name")
    readonly_fields = ("created_at", "updated_at")
