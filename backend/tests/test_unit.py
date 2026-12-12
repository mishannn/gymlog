from __future__ import annotations

from app.approval import PENDING_APPROVAL_REASON, user_state
from app.catalog import (
    normalize_text,
    resolve_exercise_muscle_group,
    secondary_muscle_groups,
)
from app.config import Settings
from app.i18n import detect_locale, resolve_locale
from app.security import safe_next
from app.services.accounts import verify_password
from app.services.oauth import is_private_hostname
from app.services.sync import merge_notes
from app.timeutils import date_key_in_timezone, shift_date_key, start_of_week_key


def test_muscle_group_resolver():
    base = {
        "name": "",
        "name_ru": "",
        "category": "upper legs",
        "target": "glutes",
        "muscle_group": "glutes",
        "secondary_muscles": [],
    }
    assert (
        resolve_exercise_muscle_group(
            {**base, "name": "leg extension", "name_ru": "Разгибание ног", "target": "quads"}
        )
        == "quads"
    )
    assert (
        resolve_exercise_muscle_group(
            {
                **base,
                "name": "barbell full squat",
                "name_ru": "Приседания со штангой",
                "target": "glutes",
            }
        )
        == "quads"
    )
    assert (
        resolve_exercise_muscle_group(
            {
                **base,
                "category": "upper arms",
                "name": "barbell curl",
                "name_ru": "Подъём штанги на бицепс",
                "target": "biceps",
            }
        )
        == "biceps"
    )
    assert (
        resolve_exercise_muscle_group(
            {
                **base,
                "category": "waist",
                "name": "3/4 sit-up",
                "name_ru": "Скручивания 3/4",
                "target": "abs",
            }
        )
        == "core"
    )
    assert sorted(secondary_muscle_groups({"target": "glutes", "secondary_muscles": ["quads", "hamstrings"]}, "quads")) == [
        "glutes",
        "hamstrings",
    ]


def test_normalization_and_dates():
    assert normalize_text("  ЖИМ  Штанги — лёжа!  ") == "жим штанги лежа"
    instant = 1767268800000  # 2026-01-01T12:00:00Z
    assert date_key_in_timezone("Pacific/Kiritimati", instant) == "2026-01-02"
    assert date_key_in_timezone("America/Los_Angeles", instant) == "2026-01-01"
    assert shift_date_key("2026-12-01", -1) == "2026-11-30"
    assert start_of_week_key("2026-12-01") == "2026-11-30"
    assert start_of_week_key("2026-11-30") == "2026-11-30"


def test_merge_notes():
    assert merge_notes("", "new") == "new"
    assert merge_notes("old", "") == "old"
    assert merge_notes("bench 80", "bench 80 x5") == "bench 80 x5"
    assert merge_notes("a", "b") == "a\n\n---\n\nb"


def test_private_hostname_guard():
    for host in (
        "localhost",
        "app.local",
        "127.0.0.1",
        "10.1.2.3",
        "192.168.1.1",
        "172.20.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "[::1]",
        "[::ffff:127.0.0.1]",
        "[fe80::1]",
        "[fd00::1]",
    ):
        assert is_private_hostname(host) is True
    for host in ("example.com", "opencode.ai", "8.8.8.8"):
        assert is_private_hostname(host) is False


def test_locale_detection():
    assert detect_locale("ru-RU,ru;q=0.9,en;q=0.8") == "ru"
    assert detect_locale("en-US,en;q=0.9,ru;q=0.8") == "en"
    assert detect_locale("de-DE,de;q=0.9,ru;q=0.4") == "ru"
    assert detect_locale("de-DE,de;q=0.9") == "en"
    assert detect_locale("ru;q=0,en;q=0.5") == "en"
    assert detect_locale() == "en"
    assert resolve_locale(explicit="en", cookie="ru", accept_language="ru-RU") == "en"
    assert resolve_locale(cookie="ru", accept_language="en-US") == "ru"
    assert resolve_locale(explicit="de", cookie="de", accept_language="ru-RU") == "ru"


def test_safe_next_and_app_home():
    assert safe_next("/admin/panel") == "/admin/panel"
    assert safe_next("/admin/panel?tab=users") == "/admin/panel?tab=users"
    assert safe_next("https://evil.example") == "/"
    assert safe_next("//evil.example/path") == "/"
    assert safe_next("/\\evil.example") == "/"
    assert safe_next("javascript:alert(1)") == "/"
    assert safe_next("/path\nSet-Cookie: x=1") == "/"
    assert safe_next(None) == "/"
    assert Settings(app_home_url="https://mishannn.github.io/gymlog/").app_home == "https://mishannn.github.io/gymlog/"
    assert Settings(app_home_url="  ", app_origin="http://localhost:5173").app_home == "http://localhost:5173"


def test_better_auth_scrypt_hashes_are_accepted():
    import hashlib
    import unicodedata

    password = "legacy-password-123"
    salt = "00112233445566778899aabbccddeeff"
    key = hashlib.scrypt(
        unicodedata.normalize("NFKC", password).encode(),
        salt=salt.encode(),
        n=16384,
        r=16,
        p=1,
        dklen=64,
        maxmem=128 * 16384 * 16 * 2,
    )
    valid, needs_rehash = verify_password(password, f"{salt}:{key.hex()}")
    assert valid is True
    assert needs_rehash is True
    assert verify_password("wrong", f"{salt}:{key.hex()}")[0] is False


def test_approval_state():
    assert user_state(approval_status="pending", banned=True) == "pending"
    assert user_state(approval_status="rejected", banned=True) == "rejected"
    assert user_state(banned=True, ban_reason=PENDING_APPROVAL_REASON) == "pending"
    assert user_state(approval_status="approved", banned=True) == "banned"
    assert user_state(approval_status="approved", banned=False, role="admin") == "admin"
    assert user_state(role="user", banned=False) == "approved"
