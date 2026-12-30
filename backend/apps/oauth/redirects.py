import ipaddress
import re
import socket
from urllib.parse import urlsplit

from .utils import coerce_string_list

LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

SPECIAL_USE_PREFIXES = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("192.88.99.0/24"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("100::/64"),
    ipaddress.ip_network("2001::/32"),
    ipaddress.ip_network("2001:2::/48"),
    ipaddress.ip_network("2001:10::/28"),
    ipaddress.ip_network("2001:20::/28"),
    ipaddress.ip_network("2001:db8::/32"),
    ipaddress.ip_network("2002::/16"),
    ipaddress.ip_network("3fff::/20"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
]

_DOMAIN_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_NUMERIC_HOST_RE = re.compile(r"^(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+)){0,3}$")


def _parse_url(value: str):
    if not isinstance(value, str):
        return None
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


def _ip_is_special(addr) -> bool:
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if (
        not addr.is_global
        or addr.is_private
        or addr.is_multicast
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_unspecified
        or addr.is_reserved
    ):
        return True
    for prefix in SPECIAL_USE_PREFIXES:
        if addr.version == prefix.version and addr in prefix:
            return True
    return False


def is_private_hostname(hostname: str) -> bool:
    host = (hostname or "").strip().lower()
    if not host:
        return False
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if "%" in host:
        # Zone identifiers and percent-encoded hosts are not valid public names.
        return True
    host = host.rstrip(".")
    if not host:
        return True
    if (
        host == "localhost"
        or host.endswith(".localhost")
        or host.endswith(".local")
        or host.endswith(".internal")
        or host.endswith(".home.arpa")
    ):
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return _ip_is_special(addr)
    # Reject decimal/octal/hex IPv4 forms (e.g. 127.1, 2130706433, 0x7f000001).
    if _NUMERIC_HOST_RE.fullmatch(host):
        try:
            packed = socket.inet_aton(host)
            addr = ipaddress.IPv4Address(packed)
        except (OSError, ValueError):
            return True
        return _ip_is_special(addr)
    if ":" in host:
        return True
    return False


def _has_unsafe_url_chars(value: str) -> bool:
    for ch in value:
        code = ord(ch)
        if code < 0x20 or code == 0x7F or ch.isspace():
            return True
    return any(ch in value for ch in ("\\", "*"))


def _valid_host(host: str, *, bracketed: bool) -> bool:
    if not host:
        return False
    if bracketed:
        if "%" in host:
            return False
        try:
            return ipaddress.ip_address(host).version == 6
        except ValueError:
            return False
    if len(host) > 253 or "%" in host or ":" in host or "[" in host or "]" in host:
        return False
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return addr.version == 4 and str(addr) == host
    if _NUMERIC_HOST_RE.fullmatch(host):
        return False
    labels = host.split(".")
    if len(labels) > 127:
        return False
    return all(_DOMAIN_LABEL_RE.fullmatch(label) for label in labels)


def is_allowed_redirect_uri(value: str) -> bool:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 2048
        or "#" in value
        or _has_unsafe_url_chars(value)
    ):
        return False
    parts = _parse_url(value)
    if parts is None or parts.netloc == "":
        return False
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        return False
    if parts.fragment != "":
        return False
    host = parts.hostname or ""
    bracketed = parts.netloc.startswith("[")
    if not _valid_host(host.lower(), bracketed=bracketed):
        return False
    if parts.scheme == "https":
        return True
    if parts.scheme == "http":
        return host.lower() in LOOPBACK_HOSTS
    return False


def is_loopback_redirect_uri(value: str | None) -> bool:
    if value is None or not isinstance(value, str):
        return False
    parts = _parse_url(value)
    if parts is None or parts.scheme not in ("http", "https"):
        return False
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        return False
    return (parts.hostname or "").lower() in LOOPBACK_HOSTS


def redirect_uri_allowed(registered: list[str], requested: str) -> bool:
    registered = coerce_string_list(registered)
    if not is_allowed_redirect_uri(requested):
        return False
    for uri in registered:
        if uri == requested:
            return True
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
    if client is None or not is_allowed_redirect_uri(requested):
        return False
    registered = coerce_string_list(_client_value(client, "redirect_uris", []))
    discovery_id = _client_value(client, "client_discovery_id", None)
    if discovery_id:
        return redirect_uri_allowed(registered, requested)
    return requested in registered


def is_public_https_url(value: str) -> bool:
    if not is_allowed_redirect_uri(value):
        return False
    parts = _parse_url(value)
    if parts is None or parts.scheme != "https":
        return False
    host = parts.hostname or ""
    return not is_private_hostname(host)


# Backwards-friendly aliases matching the Go names used in reference tests.
IsPrivateHostname = is_private_hostname
IsPublicHTTPSURL = is_public_https_url
IsAllowedRedirectURI = is_allowed_redirect_uri
RedirectURIAllowed = redirect_uri_allowed
RedirectURIAllowedForClient = redirect_uri_allowed_for_client
