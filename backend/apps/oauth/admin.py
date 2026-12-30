from django import forms
from django.contrib import admin

from .models import OAuthClient, OAuthResource


class OAuthClientAdminForm(forms.ModelForm):
    client_secret = forms.CharField(
        required=False,
        widget=forms.PasswordInput(render_value=False),
        help_text="Leave blank to keep the existing secret.",
    )

    class Meta:
        model = OAuthClient
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "client_secret" in self.fields:
            self.fields["client_secret"].initial = ""

    def save(self, commit=True):
        submitted = self.cleaned_data.get("client_secret") or ""
        if not submitted and not self.instance._state.adding:
            existing = (
                OAuthClient.objects.filter(pk=self.instance.pk)
                .values_list("client_secret", flat=True)
                .first()
            )
            self.instance.client_secret = existing
        elif not submitted:
            self.instance.client_secret = None
        else:
            self.instance.client_secret = submitted
        return super().save(commit=commit)


@admin.register(OAuthClient)
class OAuthClientAdmin(admin.ModelAdmin):
    form = OAuthClientAdminForm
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
