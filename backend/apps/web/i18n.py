"""Compatibility exports for locale helpers (ported from Go internal/web)."""

from apps.accounts.i18n import (  # noqa: F401
    admin_notice,
    detect_locale,
    normalize_locale,
    request_locale,
    resolve_locale,
    scope_label,
    translate,
)

NormalizeLocale = normalize_locale
DetectLocale = detect_locale
ResolveLocale = resolve_locale
T = translate
RequestLocale = request_locale
ScopeLabel = scope_label
