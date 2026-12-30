"""Password hash compatibility with the Go backend and legacy Better Auth."""

import base64
import hashlib
import hmac
import secrets
import unicodedata

from argon2.low_level import Type, hash_secret_raw
from django.contrib.auth.hashers import BasePasswordHasher

# Bounds for legacy Argon2id parameters read from stored hashes so a corrupt or
# hostile row cannot trigger an unbounded allocation / CPU burn on login.
_MAX_ARGON2_MEMORY = 262144  # KiB (256 MiB)
_MAX_ARGON2_TIME = 10
_MAX_ARGON2_PARALLELISM = 16
_MAX_ARGON2_HASH_LEN = 64
_MAX_ARGON2_SALT_LEN = 64
_DUMMY_SALT = b"gymlog-dummy-slt"


def _burn_password_check(password: str) -> None:
    """Spend the same Argon2 work as a real check (timing equalisation)."""
    try:
        hash_secret_raw(
            secret=(password or "").encode(),
            salt=_DUMMY_SALT,
            time_cost=2,
            memory_cost=19456,
            parallelism=1,
            hash_len=32,
            type=Type.ID,
        )
    except Exception:
        pass


def _b64decode(value: str) -> bytes:
    value = value.strip()
    try:
        return base64.b64decode(value + "=" * (-len(value) % 4), validate=True)
    except Exception:
        return base64.b64decode(value)


def _argon2_parts(raw: str):
    parts = raw.split("$")
    if len(parts) != 6 or parts[1] != "argon2id" or parts[2] != "v=19":
        raise ValueError("Unsupported Argon2id hash")
    params = {}
    for item in parts[3].split(","):
        key, sep, value = item.partition("=")
        if not sep or key not in ("m", "t", "p"):
            raise ValueError("Invalid Argon2id parameters")
        params[key] = int(value)
    salt = _b64decode(parts[4])
    expected = _b64decode(parts[5])
    if not expected:
        raise ValueError("Empty password hash")
    return params, salt, expected


def verify_raw_go_password(password: str, stored: str) -> tuple[bool, bool]:
    """Verify a raw Go/Better Auth hash and return (valid, needs_rehash)."""
    if not stored:
        _burn_password_check(password)
        return False, False
    if stored.startswith("$argon2"):
        try:
            params, salt, expected = _argon2_parts(stored)
            memory_cost = int(params.get("m", 65536))
            time_cost = int(params.get("t", 3))
            parallelism = int(params.get("p", 4))
            if (
                memory_cost <= 0
                or memory_cost > _MAX_ARGON2_MEMORY
                or time_cost <= 0
                or time_cost > _MAX_ARGON2_TIME
                or parallelism <= 0
                or parallelism > _MAX_ARGON2_PARALLELISM
                or not salt
                or len(salt) > _MAX_ARGON2_SALT_LEN
                or len(expected) > _MAX_ARGON2_HASH_LEN
            ):
                raise ValueError("Argon2id parameters out of bounds")
            actual = hash_secret_raw(
                secret=password.encode(),
                salt=salt,
                time_cost=time_cost,
                memory_cost=memory_cost,
                parallelism=parallelism,
                hash_len=len(expected),
                type=Type.ID,
            )
        except Exception:
            _burn_password_check(password)
            return False, False
        valid = hmac.compare_digest(actual, expected)
        needs_rehash = valid and (
            params.get("m") != 19456 or params.get("t") != 2 or params.get("p") != 1 or len(expected) != 32
        )
        return valid, needs_rehash
    salt, sep, expected_hex = stored.partition(":")
    if not sep or not salt or len(salt) > 256 or len(expected_hex) > 512:
        _burn_password_check(password)
        return False, False
    normalized = unicodedata.normalize("NFKC", password).encode()
    try:
        actual = hashlib.scrypt(normalized, salt=salt.encode(), n=16384, r=16, p=1, dklen=64, maxmem=64 * 1024 * 1024)
    except (ValueError, MemoryError, OverflowError):
        _burn_password_check(password)
        return False, False
    valid = hmac.compare_digest(actual.hex(), expected_hex.lower())
    return valid, valid


def _raw_argon2(raw: str) -> str:
    return "argon2id_go$" + raw


class GoArgon2idHasher(BasePasswordHasher):
    algorithm = "argon2id_go"
    library = ("argon2-cffi", "25.1.0")

    def salt(self):
        # 16 printable bytes map to the Go backend's 16-byte salt.
        return base64.urlsafe_b64encode(secrets.token_bytes(12)).decode().rstrip("=")

    def encode(self, password, salt, **kwargs):
        # Django supplies a short random salt; use 16 bytes as the Go backend does.
        salt_bytes = (salt.encode()[:16]).ljust(16, b"\0")
        raw = hash_secret_raw(
            secret=password.encode(),
            salt=salt_bytes,
            time_cost=2,
            memory_cost=19456,
            parallelism=1,
            hash_len=32,
            type=Type.ID,
        )
        encoded_salt = base64.b64encode(salt_bytes).decode().rstrip("=")
        encoded_hash = base64.b64encode(raw).decode().rstrip("=")
        return f"argon2id_go$$argon2id$v=19$m=19456,t=2,p=1${encoded_salt}${encoded_hash}"

    def verify(self, password, encoded):
        if not encoded.startswith("argon2id_go$"):
            return False
        valid, _ = verify_raw_go_password(password, encoded[len("argon2id_go$") :])
        return valid

    def safe_summary(self, encoded):
        return {"algorithm": self.algorithm, "work factors": "m=19456,t=2,p=1"}

    def must_update(self, encoded):
        if not encoded.startswith("argon2id_go$"):
            return True
        raw = encoded[len("argon2id_go$") :]
        try:
            params, _salt, expected = _argon2_parts(raw)
        except Exception:
            return True
        return (
            params.get("m") != 19456
            or params.get("t") != 2
            or params.get("p") != 1
            or len(expected) != 32
        )


class LegacyBetterAuthScryptHasher(BasePasswordHasher):
    algorithm = "scrypt_legacy"
    library = ("hashlib.scrypt", "")

    def encode(self, password, salt, **kwargs):
        return "scrypt_legacy$" + self._make_raw(password, salt)

    def _make_raw(self, password, salt):
        normalized = unicodedata.normalize("NFKC", password).encode()
        salt_bytes = salt.encode() if isinstance(salt, str) else salt
        if not salt_bytes:
            salt_bytes = secrets.token_hex(16).encode()
        key = hashlib.scrypt(normalized, salt=salt_bytes, n=16384, r=16, p=1, dklen=64, maxmem=64 * 1024 * 1024)
        return salt_bytes.decode(errors="ignore") + ":" + key.hex()

    def verify(self, password, encoded):
        if not encoded.startswith("scrypt_legacy$"):
            return False
        valid, _ = verify_raw_go_password(password, encoded[len("scrypt_legacy$") :])
        return valid

    def safe_summary(self, encoded):
        return {"algorithm": self.algorithm, "salt": "****"}

    def must_update(self, encoded):
        return True


def wrap_imported_hash(raw: str) -> str:
    """Convert a raw Go/Better Auth hash into a Django-discoverable value."""
    if raw.startswith(("argon2id_go$", "scrypt_legacy$")):
        return raw
    if raw.startswith("$argon2"):
        return _raw_argon2(raw)
    return "scrypt_legacy$" + raw


def is_known_django_hash(value: str) -> bool:
    return value.startswith(("argon2id_go$", "scrypt_legacy$", "argon2$", "pbkdf2_sha256$"))


def hash_password_value(password: str) -> str:
    """Hash a new password with the Go-compatible Argon2id parameters."""
    hasher = GoArgon2idHasher()
    return hasher.encode(password, hasher.salt())


def verify_password_hash(password: str, stored: str | None) -> tuple[bool, bool]:
    """Verify any stored hash and return (valid, needs_rehash).

    Supports the wrapped Django formats written by this project, raw Go/Better
    Auth hashes imported from an existing database, and standard Django hashes.
    """
    if not stored:
        _burn_password_check(password)
        return False, False
    value = str(stored)
    if value.startswith("argon2id_go$"):
        return verify_raw_go_password(password, value[len("argon2id_go$") :])
    if value.startswith("scrypt_legacy$"):
        valid, _ = verify_raw_go_password(password, value[len("scrypt_legacy$") :])
        return valid, valid
    if value.startswith("$argon2"):
        valid, needs = verify_raw_go_password(password, value)
        return valid, valid and needs
    # Raw Better Auth scrypt hashes are salt:hex; Django hashes use "$".
    if ":" in value and "$" not in value:
        valid, _ = verify_raw_go_password(password, value)
        return valid, valid
    if value.startswith("pbkdf2_"):
        parts = value.split("$")
        try:
            iterations = int(parts[1]) if len(parts) >= 4 else 0
        except ValueError:
            iterations = 0
        if iterations < 1 or iterations > 5_000_000:
            _burn_password_check(password)
            return False, False
    try:
        from django.contrib.auth.hashers import identify_hasher

        hasher = identify_hasher(value)
        valid = bool(hasher.verify(password, value))
        try:
            needs = hasher.algorithm != GoArgon2idHasher.algorithm or hasher.must_update(value)
        except Exception:
            needs = True
        return valid, valid and needs
    except Exception:
        _burn_password_check(password)
        return False, False


HashPassword = hash_password_value
VerifyPassword = verify_password_hash
