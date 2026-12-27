import pytest

from driftogram.redact import MASK, redact


@pytest.mark.parametrize("secret", [
    "sk-" + "abcd1234" * 4,
    "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
    "xoxb-1234567890-abcdefghij",
    "AKIAABCDEFGHIJKLMNOP",
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk",
])
def test_known_key_shapes(secret):
    out = redact(f"use {secret} here")
    assert secret not in out and MASK in out


def test_assignments_and_urls():
    assert redact("export DB_PASSWORD='hunter2hunter2'") == f"export DB_PASSWORD={MASK}"
    assert redact("postgres://admin:s3cretpw@db.internal/app") == f"postgres://admin:{MASK}@db.internal/app"
    assert "-----BEGIN" not in redact("-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----")


def test_ordinary_text_is_untouched():
    text = "make the token count per topic histogram, password field optional"
    assert redact(text) == text
    assert redact("") == ""
