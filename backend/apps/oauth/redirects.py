from urllib.parse import urlsplit

from .utils import coerce_string_list

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _parse_url(value: str):
    try:
        parts = urlsplit(value)
    except Exception:
        return None
    # Validate a port if present; urllib parse_* can defer the error.
    try:
        _ = parts.port
    except ValueError:
        return None
    return parts


def is_private_hostname(hostname: str) -> bool:
    host = (hostname or "").strip().lower()
    if not host:
        return False
    host = host.lstrip("[").rstrip("]")
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".local"):
        return True
    if ":" in host:
        return True
    parts = host.split(".")
    if len(parts) == 4:
        nums: list[int] = []
        all_digits = True
        for part in parts:
            if part == "" or not part.isdigit():
                all_digits = False
                break
            try:
                nums.append(int(part))
            except ValueError:
                all_digits = False
                break
        if all_digits:
            a, b = nums[0], nums[1]
            return (
                a == 0
                or a == 10
                or a == 127
                or (a == 100 and 64 <= b <= 127)
                or (a == 169 and b == 254)
                or (a == 172 and 16 <= b <= 31)
                or (a == 192 and b == 168)
                or a >= 224
            )
    return False


def is_allowed_redirect_uri(value: str) -> bool:
    if not value or len(value) > 2048 or any(ch in value for ch in " \t\r\n*") or "#" in value:
        return False
    parts = _parse_url(value)
    if parts is None or parts.netloc == "":
        return False
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        return False
    if parts.fragment != "":
        return False
    host = parts.hostname or ""
    if parts.scheme == "https":
        return host != ""
    if parts.scheme == "http":
        return host.lower() in LOOPBACK_HOSTS
    return False


def is_loopback_redirect_uri(value: str | None) -> bool:
    if value is None or not isinstance(value, str):
        return False
    parts = _parse_url(value)
    if parts is None or parts.scheme not in ("http", "https"):
        return False
    return (parts.hostname or "").lower() in LOOPBACK_HOSTS


def redirect_uri_allowed(registered: list[str], requested: str) -> bool:
    registered = coerce_string_list(registered)
    for uri in registered:
        if uri == requested:
            return True
    if not is_allowed_redirect_uri(requested):
        return False
    req = _parse_url(requested)
    if req is None or not is_loopback_redirect_uri(requested):
        return False
    for uri in registered:
        reg = _parse_url(uri)
        if reg is None or not is_loopback_redirect_uri(uri):
            continue
        if (
            reg.scheme == req.scheme
            and (reg.hostname or "").lower() == (req.hostname or "").lower()
            and reg.path == req.path
            and (reg.query or "") == (req.query or "")
        ):
            return True
    return False


def _client_value(client, name: str, default=None):
    if isinstance(client, dict):
        return client.get(name, default)
    return getattr(client, name, default)


def redirect_uri_allowed_for_client(client, requested: str) -> bool:
    if client is None:
        return False
    registered = coerce_string_list(_client_value(client, "redirect_uris", []))
    discovery_id = _client_value(client, "client_discovery_id", None)
    if discovery_id:
        return redirect_uri_allowed(registered, requested)
    return requested in registered


def is_public_https_url(value: str) -> bool:
    parts = _parse_url(value)
    if parts is None:
        return False
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        return False
    if parts.fragment != "":
        return False
    host = parts.hostname or ""
    return parts.scheme == "https" and parts.netloc != "" and not is_private_hostname(host)


# Backwards-friendly aliases matching the Go names used in reference tests.
IsPrivateHostname = is_private_hostname
IsPublicHTTPSURL = is_public_https_url
IsAllowedRedirectURI = is_allowed_redirect_uri
RedirectURIAllowed = redirect_uri_allowed
RedirectURIAllowedForClient = redirect_uri_allowed_for_client
