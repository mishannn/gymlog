"""Django admin for accounts, audit, approvals and the training workout hook."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone
from functools import wraps

from django import forms
from django.apps import apps as django_apps
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.http import HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from apps.common.errors import HTTPError

from . import admin_services, audit, services
from .admin_services import find_workout_model
from .models import AdminAudit, Approval, RateLimit, User
from .middleware import add_security_headers
from .security import client_ip

admin.site.site_header = "Gymlog administration"
admin.site.site_title = "Gymlog admin"
admin.site.index_title = "Administration"
# Unmatched /admin/... paths fall through to apps.accounts.urls, which returns
# 404 JSON for removed legacy endpoints instead of redirecting to admin login.
admin.site.final_catch_all_view = False

# Ensure admin views carry the same security headers even before the project
# MIDDLEWARE list is updated (see report).
_original_admin_view = admin.site.admin_view


def _admin_view_with_headers(view, cacheable=False):
    wrapped = _original_admin_view(view, cacheable=cacheable)

    @wraps(wrapped)
    def with_headers(request, *args, **kwargs):
        response = wrapped(request, *args, **kwargs)
        if hasattr(response, "__setitem__"):
            add_security_headers(response, path=request.path)
        return response

    return with_headers


admin.site.admin_view = _admin_view_with_headers

_original_admin_login = admin.site.login


@wraps(_original_admin_login)
def _admin_login_with_headers(request, *args, **kwargs):
    response = _original_admin_login(request, *args, **kwargs)
    if hasattr(response, "__setitem__"):
        add_security_headers(response, path=request.path)
    return response


admin.site.login = _admin_login_with_headers


def _approval_of(user):
    try:
        return user.approval
    except Approval.DoesNotExist:
        return None


def _format_ms(value):
    if value in (None, "", 0):
        return "—"
    try:
        dt = datetime.fromtimestamp(int(value) / 1000.0, tz=dt_timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return str(value)


class AdminUserAddForm(forms.ModelForm):
    password1 = forms.CharField(
        label="Password", widget=forms.PasswordInput, min_length=8, max_length=200
    )
    password2 = forms.CharField(
        label="Repeat password", widget=forms.PasswordInput, min_length=8, max_length=200
    )

    class Meta:
        model = User
        fields = ("email", "name", "role")

    def clean_email(self):
        email = services.normalize_email(self.cleaned_data.get("email"))
        if not email:
            raise ValidationError("Email is required.")
        if services.get_user_by_email(email) is not None:
            raise ValidationError("A user with this email already exists.")
        return email

    def clean_name(self):
        name = (self.cleaned_data.get("name") or "").strip()
        if not name:
            raise ValidationError("Enter a name.")
        return name

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 is not None and len(p1) < 8:
            self.add_error("password1", "The password must be at least 8 characters.")
        if p1 is not None and len(p1) > 200:
            self.add_error("password1", "The password must be at most 200 characters.")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "The passwords do not match.")
        return cleaned


class AdminUserChangeForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("email", "name", "role", "banned", "ban_reason")

    def clean(self):
        cleaned = super().clean()
        request = getattr(self, "_request", None)
        actor = getattr(request, "user", None)
        original = User.objects.filter(pk=self.instance.pk).first()
        if original is None:
            raise ValidationError("User not found.")
        new_role = cleaned.get("role", original.role)
        new_banned = bool(cleaned.get("banned", original.banned))
        active_admins = services.count_active_admins()
        if new_role == "user" and services.is_admin_role(original.role) and original.role != "user":
            if actor is not None and original.id == getattr(actor, "id", None):
                raise ValidationError("You cannot remove your own admin role.")
            if active_admins <= 1:
                raise ValidationError("The last active administrator is protected.")
        if new_banned and not original.banned:
            if actor is not None and original.id == getattr(actor, "id", None):
                raise ValidationError("You cannot ban your own account.")
            if services.is_admin_role(original.role) and active_admins <= 1:
                raise ValidationError("The last active administrator is protected.")
        if not new_banned and original.banned:
            approval = services.approval_status(original.id)
            if approval in ("pending", "rejected"):
                raise ValidationError(
                    "A pending registration must be approved through the admin panel."
                )
        return cleaned


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = (
        "email",
        "name",
        "role",
        "banned",
        "approval_column",
        "state_column",
        "created_column",
    )
    list_filter = ("role", "banned")
    search_fields = ("email", "name")
    ordering = ("-created_at",)
    actions = (
        "approve_selected",
        "reject_selected",
        "ban_selected",
        "unban_selected",
        "make_admin_selected",
        "make_user_selected",
    )
    list_per_page = 50
    change_form_template = "admin/accounts/user/change_form.html"

    def get_form(self, request, obj=None, change=False, **kwargs):
        base_form = AdminUserAddForm if obj is None else AdminUserChangeForm
        self.form = base_form
        form_class = super().get_form(request, obj, change=change, **kwargs)
        if form_class is None:
            return None

        class RequestForm(form_class):
            def __init__(self, *args, **inner_kwargs):
                self._request = request
                super().__init__(*args, **inner_kwargs)

        RequestForm.__name__ = form_class.__name__
        return RequestForm

    def get_fieldsets(self, request, obj=None):
        if obj is None:
            return (
                ("Account", {"fields": ("email", "name", "role")}),
                ("Password", {"fields": ("password1", "password2")}),
            )
        return (
            ("Account", {"fields": ("email", "name", "role", "id", "created_at", "updated_at")}),
            ("Access", {"fields": ("banned", "ban_reason")}),
            ("Approval", {"fields": ("approval_info",)}),
        )

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        return (
            "email",
            "name",
            "id",
            "created_at",
            "updated_at",
            "approval_info",
        )

    @admin.display(description="Approval")
    def approval_column(self, obj):
        approval = _approval_of(obj)
        return approval.status if approval else "—"

    @admin.display(description="State")
    def state_column(self, obj):
        return services.state_for_user(obj)

    @admin.display(description="Created", ordering="created_at")
    def created_column(self, obj):
        if not obj.created_at:
            return "—"
        return obj.created_at.strftime("%Y-%m-%d %H:%M")

    @admin.display(description="Approval details")
    def approval_info(self, obj):
        approval = _approval_of(obj)
        if approval is None:
            return "No approval row (administrator-created account)."
        parts = [f"status={approval.status}"]
        if approval.requested_at:
            parts.append(f"requested={_format_ms(approval.requested_at)}")
        if approval.reviewed_at is not None:
            parts.append(f"reviewed={_format_ms(approval.reviewed_at)}")
        if approval.reviewed_by:
            parts.append(f"reviewed_by={approval.reviewed_by}")
        if approval.note:
            parts.append(f"note={approval.note}")
        return " · ".join(parts)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("approval")

    def save_model(self, request, obj, form, change):
        if not change:
            password = form.cleaned_data.get("password1", "")
            try:
                created = services.create_user(
                    email=obj.email,
                    password=password,
                    name=obj.name,
                    role=obj.role or "user",
                    approved=True,
                    reviewer_id=request.user.id,
                )
            except services.UserAlreadyExists:
                raise ValidationError("A user with this email already exists.")
            audit.record_admin_audit(
                actor_user_id=request.user.id,
                action="user.create",
                target_type="user",
                target_id=created.id,
                detail={"role": created.role},
                ip_address=client_ip(request),
            )
            # Keep form.instance persisted for save_related/log_change.
            obj.id = created.id
            obj.password = created.password
            obj.banned = created.banned
            obj.ban_reason = created.ban_reason
            obj.created_at = created.created_at
            obj.updated_at = created.updated_at
            obj._state.adding = False
            return
        original = User.objects.filter(pk=obj.pk).first()
        if original is None:
            return
        ip = client_ip(request)
        if obj.role != original.role:
            services.set_role(request.user, obj.pk, obj.role, ip)
        if obj.banned != original.banned:
            if obj.banned:
                services.ban_user(request.user, obj.pk, form.cleaned_data.get("ban_reason"), ip)
            else:
                services.unban_user(request.user, obj.pk, ip)
        elif obj.banned and original.banned and obj.ban_reason != original.ban_reason:
            services.ban_user(request.user, obj.pk, form.cleaned_data.get("ban_reason"), ip)
        refreshed = User.objects.filter(pk=obj.pk).first()
        if refreshed is not None:
            obj.role = refreshed.role
            obj.banned = refreshed.banned
            obj.ban_reason = refreshed.ban_reason
            obj.updated_at = refreshed.updated_at

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    @admin.action(description="Approve selected registrations")
    def approve_selected(self, request, queryset):
        actor = request.user
        ip = client_ip(request)
        for user in queryset:
            try:
                services.approve_user(user.id, actor.id)
                audit.record_admin_audit(
                    actor_user_id=actor.id,
                    action="user.approve",
                    target_type="user",
                    target_id=user.id,
                    detail=None,
                    ip_address=ip,
                )
                self.message_user(request, f"{user.email}: approved.", level=messages.SUCCESS)
            except (HTTPError, services.UserNotFound) as exc:
                self.message_user(
                    request,
                    f"{user.email}: {getattr(exc, 'message', str(exc))}",
                    level=messages.ERROR,
                )
            except Exception:
                self.message_user(
                    request, f"{user.email}: the action could not be completed.", level=messages.ERROR
                )

    @admin.action(description="Reject selected registrations")
    def reject_selected(self, request, queryset):
        actor = request.user
        ip = client_ip(request)
        for user in queryset:
            if user.id == actor.id:
                self.message_user(request, "This is your account.", level=messages.WARNING)
                continue
            try:
                services.reject_user(user.id, actor.id, None)
                audit.record_admin_audit(
                    actor_user_id=actor.id,
                    action="user.reject",
                    target_type="user",
                    target_id=user.id,
                    detail=None,
                    ip_address=ip,
                )
                self.message_user(request, f"{user.email}: rejected.", level=messages.SUCCESS)
            except (HTTPError, services.UserNotFound) as exc:
                self.message_user(
                    request,
                    f"{user.email}: {getattr(exc, 'message', str(exc))}",
                    level=messages.ERROR,
                )
            except Exception:
                self.message_user(
                    request, f"{user.email}: the action could not be completed.", level=messages.ERROR
                )

    @admin.action(description="Ban selected users")
    def ban_selected(self, request, queryset):
        actor = request.user
        ip = client_ip(request)
        for user in queryset:
            try:
                services.ban_user(actor, user.id, request.POST.get("ban_reason") or "", ip)
                self.message_user(request, f"{user.email}: banned.", level=messages.SUCCESS)
            except (HTTPError, services.UserNotFound) as exc:
                self.message_user(
                    request,
                    f"{user.email}: {getattr(exc, 'message', str(exc))}",
                    level=messages.ERROR,
                )

    @admin.action(description="Unban selected users")
    def unban_selected(self, request, queryset):
        actor = request.user
        ip = client_ip(request)
        for user in queryset:
            try:
                services.unban_user(actor, user.id, ip)
                self.message_user(request, f"{user.email}: unbanned.", level=messages.SUCCESS)
            except (HTTPError, services.UserNotFound) as exc:
                self.message_user(
                    request,
                    f"{user.email}: {getattr(exc, 'message', str(exc))}",
                    level=messages.ERROR,
                )

    @admin.action(description="Make selected users administrators")
    def make_admin_selected(self, request, queryset):
        actor = request.user
        ip = client_ip(request)
        for user in queryset:
            try:
                services.set_role(actor, user.id, "admin", ip)
                self.message_user(request, f"{user.email}: admin.", level=messages.SUCCESS)
            except (HTTPError, services.UserNotFound) as exc:
                self.message_user(
                    request,
                    f"{user.email}: {getattr(exc, 'message', str(exc))}",
                    level=messages.ERROR,
                )

    @admin.action(description="Make selected users regular users")
    def make_user_selected(self, request, queryset):
        actor = request.user
        ip = client_ip(request)
        for user in queryset:
            try:
                services.set_role(actor, user.id, "user", ip)
                self.message_user(request, f"{user.email}: user.", level=messages.SUCCESS)
            except (HTTPError, services.UserNotFound) as exc:
                self.message_user(
                    request,
                    f"{user.email}: {getattr(exc, 'message', str(exc))}",
                    level=messages.ERROR,
                )

    # ----- Custom management views -----

    def get_urls(self):
        urls = [
            path(
                "approval-queue/",
                self.admin_site.admin_view(self.approval_queue_view),
                name="accounts_user_approval_queue",
            ),
            path(
                "<path:object_id>/approve/",
                self.admin_site.admin_view(self.user_action_view),
                {"action": "approve"},
                name="accounts_user_approve",
            ),
            path(
                "<path:object_id>/reject/",
                self.admin_site.admin_view(self.user_action_view),
                {"action": "reject"},
                name="accounts_user_reject",
            ),
            path(
                "<path:object_id>/ban/",
                self.admin_site.admin_view(self.user_action_view),
                {"action": "ban"},
                name="accounts_user_ban",
            ),
            path(
                "<path:object_id>/unban/",
                self.admin_site.admin_view(self.user_action_view),
                {"action": "unban"},
                name="accounts_user_unban",
            ),
            path(
                "<path:object_id>/role/",
                self.admin_site.admin_view(self.user_action_view),
                {"action": "role"},
                name="accounts_user_role",
            ),
            path(
                "<path:object_id>/permanent-delete/",
                self.admin_site.admin_view(self.permanent_delete_view),
                name="accounts_user_permanent_delete",
            ),
        ]
        return urls + super().get_urls()

    def approval_queue_view(self, request):
        pending = services.pending_users(200)
        context = {
            **self.admin_site.each_context(request),
            "title": "Approval queue",
            "pending": pending,
            "opts": self.model._meta,
        }
        return TemplateResponse(request, "admin/accounts/user/approval_queue.html", context)

    def user_action_view(self, request, object_id, action):
        target = services.get_user_by_id(object_id)
        if target is None:
            self.message_user(request, "User not found.", level=messages.ERROR)
            return HttpResponseRedirect(reverse("admin:accounts_user_changelist"))
        if request.method != "POST":
            return HttpResponseRedirect(
                reverse("admin:accounts_user_change", args=[target.pk])
            )
        actor = request.user
        ip = client_ip(request)
        try:
            if action == "approve":
                services.approve_user(target.id, actor.id)
                audit.record_admin_audit(
                    actor_user_id=actor.id,
                    action="user.approve",
                    target_type="user",
                    target_id=target.id,
                    detail=None,
                    ip_address=ip,
                )
                self.message_user(request, "Registration approved.", level=messages.SUCCESS)
            elif action == "reject":
                if target.id == actor.id:
                    raise HTTPError(400, "FORBIDDEN", "You cannot reject your own account.")
                services.reject_user(target.id, actor.id, request.POST.get("note") or None)
                audit.record_admin_audit(
                    actor_user_id=actor.id,
                    action="user.reject",
                    target_type="user",
                    target_id=target.id,
                    detail=None,
                    ip_address=ip,
                )
                self.message_user(request, "Registration rejected.", level=messages.SUCCESS)
            elif action == "ban":
                services.ban_user(actor, target.id, request.POST.get("ban_reason") or "", ip)
                self.message_user(request, "User banned.", level=messages.SUCCESS)
            elif action == "unban":
                services.unban_user(actor, target.id, ip)
                self.message_user(request, "User unbanned.", level=messages.SUCCESS)
            elif action == "role":
                services.set_role(actor, target.id, request.POST.get("role") or "", ip)
                self.message_user(request, "Role updated.", level=messages.SUCCESS)
        except (HTTPError, services.UserNotFound) as exc:
            self.message_user(request, getattr(exc, "message", str(exc)), level=messages.ERROR)
        return HttpResponseRedirect(reverse("admin:accounts_user_change", args=[target.pk]))

    def permanent_delete_view(self, request, object_id):
        target = services.get_user_by_id(object_id)
        if target is None:
            self.message_user(request, "User not found.", level=messages.ERROR)
            return HttpResponseRedirect(reverse("admin:accounts_user_changelist"))
        actor = request.user
        if target.id == getattr(actor, "id", None):
            self.message_user(
                request,
                "Delete your own account from My account.",
                level=messages.ERROR,
            )
            return HttpResponseRedirect(reverse("admin:accounts_user_change", args=[target.pk]))
        if (
            services.is_admin_role(target.role)
            and not target.banned
            and services.count_active_admins() <= 1
        ):
            self.message_user(
                request,
                "The last active administrator cannot be deleted.",
                level=messages.ERROR,
            )
            return HttpResponseRedirect(reverse("admin:accounts_user_change", args=[target.pk]))
        if request.method == "POST":
            confirm = services.normalize_email(request.POST.get("confirm_email", ""))
            if not confirm or confirm != services.normalize_email(target.email):
                self.message_user(
                    request,
                    "The email did not match. Nothing was deleted.",
                    level=messages.ERROR,
                )
                return HttpResponseRedirect(
                    reverse("admin:accounts_user_permanent_delete", args=[target.pk])
                )
            try:
                services.delete_user_data(
                    target.id,
                    actor_user_id=actor.id,
                    action="user.delete",
                    ip_address=client_ip(request),
                )
            except Exception:
                self.message_user(
                    request, "The action could not be completed.", level=messages.ERROR
                )
                return HttpResponseRedirect(
                    reverse("admin:accounts_user_permanent_delete", args=[target.pk])
                )
            self.message_user(
                request, "User and all server data deleted.", level=messages.SUCCESS
            )
            return HttpResponseRedirect(reverse("admin:accounts_user_changelist"))
        context = {
            **self.admin_site.each_context(request),
            "title": f"Permanently delete {target.email}",
            "target": target,
            "opts": self.model._meta,
        }
        return TemplateResponse(
            request, "admin/accounts/user/permanent_delete.html", context
        )

    def delete_view(self, request, object_id, extra_context=None):
        return self.permanent_delete_view(request, object_id)

    def has_delete_permission(self, request, obj=None):
        # Permanent deletion goes through the email-confirmed custom view.
        return False


class ApprovalStatusFilter(admin.SimpleListFilter):
    title = "approval status"
    parameter_name = "approval_status"

    def lookups(self, request, model_admin):
        return (
            ("pending", "Pending"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
            ("missing", "No approval row"),
        )

    def queryset(self, request, queryset):
        value = self.value()
        if value == "pending":
            return queryset.filter(approval__status=Approval.Status.PENDING)
        if value == "approved":
            return queryset.filter(approval__status=Approval.Status.APPROVED)
        if value == "rejected":
            return queryset.filter(approval__status=Approval.Status.REJECTED)
        if value == "missing":
            return queryset.filter(approval__isnull=True)
        return queryset


UserAdmin.list_filter = ("role", "banned", ApprovalStatusFilter)


@admin.register(Approval)
class ApprovalAdmin(admin.ModelAdmin):
    list_display = (
        "user_email",
        "status",
        "requested_column",
        "reviewed_column",
        "reviewed_by",
        "note",
    )
    list_filter = ("status",)
    search_fields = ("user__email", "user__name")
    ordering = ("-requested_at",)
    actions = ("approve_approvals", "reject_approvals")
    readonly_fields = tuple(f.name for f in Approval._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="User", ordering="user__email")
    def user_email(self, obj):
        return obj.user.email if obj.user_id else "—"

    @admin.display(description="Requested")
    def requested_column(self, obj):
        return _format_ms(obj.requested_at)

    @admin.display(description="Reviewed")
    def reviewed_column(self, obj):
        return _format_ms(obj.reviewed_at)

    @admin.action(description="Approve selected registrations")
    def approve_approvals(self, request, queryset):
        actor = request.user
        ip = client_ip(request)
        for approval in queryset:
            try:
                services.approve_user(approval.user_id, actor.id)
                audit.record_admin_audit(
                    actor_user_id=actor.id,
                    action="user.approve",
                    target_type="user",
                    target_id=str(approval.user_id),
                    detail=None,
                    ip_address=ip,
                )
                self.message_user(request, f"{approval.user_id}: approved.", level=messages.SUCCESS)
            except (HTTPError, services.UserNotFound) as exc:
                self.message_user(
                    request, getattr(exc, "message", str(exc)), level=messages.ERROR
                )
            except Exception:
                self.message_user(
                    request, "The action could not be completed.", level=messages.ERROR
                )

    @admin.action(description="Reject selected registrations")
    def reject_approvals(self, request, queryset):
        actor = request.user
        ip = client_ip(request)
        for approval in queryset:
            if str(approval.user_id) == actor.id:
                continue
            try:
                services.reject_user(approval.user_id, actor.id, None)
                audit.record_admin_audit(
                    actor_user_id=actor.id,
                    action="user.reject",
                    target_type="user",
                    target_id=str(approval.user_id),
                    detail=None,
                    ip_address=ip,
                )
                self.message_user(request, f"{approval.user_id}: rejected.", level=messages.SUCCESS)
            except (HTTPError, services.UserNotFound) as exc:
                self.message_user(
                    request, getattr(exc, "message", str(exc)), level=messages.ERROR
                )
            except Exception:
                self.message_user(
                    request, "The action could not be completed.", level=messages.ERROR
                )


@admin.register(AdminAudit)
class AdminAuditAdmin(admin.ModelAdmin):
    list_display = (
        "created_column",
        "actor_column",
        "action",
        "target_type",
        "target_id",
        "detail_column",
        "ip_address",
    )
    list_filter = ("action", "target_type")
    search_fields = ("action", "target_type", "target_id", "actor_user_id")
    ordering = ("-created_at",)
    readonly_fields = (
        "id",
        "actor_user_id",
        "action",
        "target_type",
        "target_id",
        "detail_display",
        "ip_address",
        "created_column",
    )
    fields = readonly_fields
    actions = []

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="When", ordering="created_at")
    def created_column(self, obj):
        return _format_ms(obj.created_at)

    @admin.display(description="Actor")
    def actor_column(self, obj):
        if not obj.actor_user_id:
            return "System"
        user = User.objects.filter(pk=obj.actor_user_id).only("email").first()
        return user.email if user else obj.actor_user_id

    @admin.display(description="Detail")
    def detail_display(self, obj):
        return audit.format_detail(obj.detail_json) or "—"

    @admin.display(description="Detail")
    def detail_column(self, obj):
        return self.detail_display(obj)


@admin.register(RateLimit)
class RateLimitAdmin(admin.ModelAdmin):
    list_display = (
        "key",
        "attempts15",
        "attempts60",
        "attempts1440",
        "blocked_until_display",
    )
    search_fields = ("key",)
    readonly_fields = tuple(f.name for f in RateLimit._meta.fields)
    fields = readonly_fields
    actions = []

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Blocked until")
    def blocked_until_display(self, obj):
        return _format_ms(obj.blocked_until)


# ----- Training workout admin (registered when the training models exist) -----

def _workout_user_lookup(model):
    user_model = User
    for field in model._meta.concrete_fields:
        if field.is_relation and getattr(field, "related_model", None) is user_model:
            return field.name, field.attname, True
    names = {f.name for f in model._meta.concrete_fields}
    for name in ("user_id", "owner_id", "user", "owner"):
        if name in names:
            return name, name, False
    return None


def _register_workout_admin():
    workout_model = find_workout_model()
    if workout_model is None or admin.site.is_registered(workout_model):
        return
    names = {f.name for f in workout_model._meta.concrete_fields}
    user_lookup = _workout_user_lookup(workout_model)

    class WorkoutDeletedFilter(admin.SimpleListFilter):
        title = "entry status"
        parameter_name = "status"

        def lookups(self, request, model_admin):
            return (("active", "Active"), ("deleted", "Deleted"))

        def queryset(self, request, queryset):
            if self.value() == "active":
                return queryset.filter(deleted_at__isnull=True)
            if self.value() == "deleted":
                return queryset.filter(deleted_at__isnull=False)
            return queryset

    def _make_query_filter(parameter_name, title):
        class QueryParamFilter(admin.SimpleListFilter):
            def lookups(self, request, model_admin):
                return ()

            def queryset(self, request, queryset):
                return queryset

        QueryParamFilter.parameter_name = parameter_name
        QueryParamFilter.title = title
        QueryParamFilter.__name__ = f"WorkoutFilter_{parameter_name}"
        return QueryParamFilter

    inline_classes = []
    for other in django_apps.get_models():
        if other._meta.app_label != workout_model._meta.app_label or other is workout_model:
            continue
        fk_field = None
        for field in other._meta.concrete_fields:
            if field.is_relation and getattr(field, "related_model", None) is workout_model:
                fk_field = field
                break
        if fk_field is None:
            continue
        attrs = {
            "model": other,
            "fk_name": fk_field.name,
            "extra": 0,
            "can_delete": False,
            "show_change_link": False,
            "readonly_fields": tuple(f.name for f in other._meta.fields),
            "fields": tuple(f.name for f in other._meta.fields),
            "has_add_permission": lambda self, request, obj=None: False,
            "has_change_permission": lambda self, request, obj=None: False,
            "has_delete_permission": lambda self, request, obj=None: False,
        }
        inline_classes.append(type(f"Admin{other.__name__}Inline", (admin.TabularInline,), attrs))

    list_display = ["pk"]
    if user_lookup:
        list_display.append("user_column")
    if "date" in names:
        list_display.append("date")
    if "note" in names:
        list_display.append("note")
    if "deleted_at" in names:
        list_display.append("deleted_column")
    if "updated_at" in names:
        list_display.append("updated_column")

    search_fields = ["pk"]
    if "date" in names:
        search_fields.append("date")
    if "note" in names:
        search_fields.append("note")
    if user_lookup and user_lookup[2]:
        search_fields.extend([f"{user_lookup[0]}__email", f"{user_lookup[0]}__name"])

    list_filter = []
    if "deleted_at" in names:
        list_filter.append(WorkoutDeletedFilter)
    list_filter.append(_make_query_filter("email", "User email"))
    if "date" in names:
        list_filter.append(_make_query_filter("date", "Date"))
    list_filter.append(_make_query_filter("id", "Workout ID"))

    def soft_delete_selected(self, request, queryset):
        for workout in queryset:
            try:
                admin_services.set_workout_deleted(
                    request.user, workout.pk, False, client_ip(request)
                )
                self.message_user(request, f"{workout.pk}: soft-deleted.", level=messages.SUCCESS)
            except HTTPError as exc:
                self.message_user(
                    request, f"{workout.pk}: {exc.message}", level=messages.ERROR
                )
            except Exception:
                self.message_user(
                    request, f"{workout.pk}: the action could not be completed.", level=messages.ERROR
                )

    def restore_selected(self, request, queryset):
        for workout in queryset:
            try:
                admin_services.set_workout_deleted(
                    request.user, workout.pk, True, client_ip(request)
                )
                self.message_user(request, f"{workout.pk}: restored.", level=messages.SUCCESS)
            except HTTPError as exc:
                self.message_user(
                    request, f"{workout.pk}: {exc.message}", level=messages.ERROR
                )
            except Exception:
                self.message_user(
                    request, f"{workout.pk}: the action could not be completed.", level=messages.ERROR
                )

    def user_column(self, obj):
        if not user_lookup:
            return "—"
        uid = getattr(obj, user_lookup[1], "")
        user = User.objects.filter(pk=uid).only("email").first()
        return user.email if user else (uid or "—")

    def deleted_column(self, obj):
        value = getattr(obj, "deleted_at", None)
        return "Deleted" if value else "Active"

    def updated_column(self, obj):
        value = getattr(obj, "updated_at", None)
        if isinstance(value, (int, float)) and value > 10_000_000_000:
            return _format_ms(value)
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M")
        return value if value is not None else "—"

    def get_queryset(self, request):
        qs = admin.ModelAdmin.get_queryset(self, request)
        params = request.GET
        email = (params.get("email") or "").strip()
        if email and user_lookup:
            if user_lookup[2]:
                qs = qs.filter(**{f"{user_lookup[0]}__email__icontains": email})
            else:
                matched = list(User.objects.filter(email__icontains=email).values_list("id", flat=True))
                qs = qs.filter(**{f"{user_lookup[1]}__in": matched})
        date = (params.get("date") or "").strip()
        if date and "date" in names:
            qs = qs.filter(date=date)
        workout_id = (params.get("id") or "").strip()
        if workout_id:
            qs = qs.filter(pk=workout_id)
        status = (params.get("status") or params.get("deleted") or "").strip()
        if "deleted_at" in names:
            if status == "deleted":
                qs = qs.filter(deleted_at__isnull=False)
            elif status == "active":
                qs = qs.filter(deleted_at__isnull=True)
        return qs

    def get_search_results(self, request, queryset, search_term):
        if search_term and user_lookup and not user_lookup[2]:
            matched_ids = list(
                User.objects.filter(email__icontains=search_term).values_list("id", flat=True)
            )
            from django.db.models import Q

            base_q = Q(**{f"{user_lookup[1]}__in": matched_ids})
            if "date" in names:
                base_q |= Q(date__icontains=search_term)
            if "note" in names:
                base_q |= Q(note__icontains=search_term)
            base_q |= Q(pk__icontains=search_term)
            return queryset.filter(base_q), False
        return admin.ModelAdmin.get_search_results(self, request, queryset, search_term)

    attrs = {
        "list_display": tuple(list_display),
        "search_fields": tuple(search_fields),
        "list_filter": tuple(list_filter),
        "ordering": ("-date",) if "date" in names else ("-pk",),
        "readonly_fields": tuple(f.name for f in workout_model._meta.fields),
        "fields": tuple(f.name for f in workout_model._meta.fields),
        "actions": ("soft_delete_selected", "restore_selected"),
        "inlines": inline_classes,
        "user_column": admin.display(description="User")(user_column),
        "deleted_column": admin.display(description="Status")(deleted_column),
        "updated_column": admin.display(description="Updated")(updated_column),
        "soft_delete_selected": admin.action(description="Soft-delete selected workouts")(soft_delete_selected),
        "restore_selected": admin.action(description="Restore selected workouts")(restore_selected),
        "get_queryset": get_queryset,
        "get_search_results": get_search_results,
        "has_add_permission": lambda self, request: False,
        "has_delete_permission": lambda self, request, obj=None: False,
    }
    WorkoutAdmin = type(
        f"{workout_model.__name__}Admin", (admin.ModelAdmin,), attrs
    )
    try:
        admin.site.register(workout_model, WorkoutAdmin)
    except admin.sites.AlreadyRegistered:
        pass


_register_workout_admin()
