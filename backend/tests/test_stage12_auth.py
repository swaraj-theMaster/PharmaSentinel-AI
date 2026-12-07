"""Unit tests for Phase C production authentication & token verification."""

from types import SimpleNamespace
import pytest
from firebase_admin import auth as fb_auth

from app import auth as auth_mod
from app.errors import ApiError


def _prod_settings():
    return SimpleNamespace(
        env="production",
        is_production=True,
        project_id="pharma-spark-test",
        require_email_verified=True,
    )


def test_production_verify_token_accepts_valid_signed_claims(monkeypatch):
    monkeypatch.setattr(auth_mod, "settings", _prod_settings)
    monkeypatch.setattr(
        auth_mod,
        "auth_client",
        lambda: SimpleNamespace(
            verify_id_token=lambda tok, check_revoked=True: {
                "uid": "u-real-1",
                "email": "verified-user@example.org",
                "email_verified": True,
                "aud": "pharma-spark-test",
                "iss": "https://securetoken.google.com/pharma-spark-test",
                "firebase": {"sign_in_provider": "password"},
            }
        ),
    )
    out = auth_mod.verify_token("Bearer valid.jwt.token")
    assert out == {"uid": "u-real-1", "email": "verified-user@example.org", "email_verified": True}


@pytest.mark.parametrize("bad_claims", [
    {"uid": "u1", "aud": "other-proj", "iss": "https://securetoken.google.com/pharma-spark-test", "firebase": {"sign_in_provider": "password"}},
    {"uid": "u1", "aud": "pharma-spark-test", "iss": "https://securetoken.google.com/other-proj", "firebase": {"sign_in_provider": "password"}},
    {"uid": "u1", "aud": "pharma-spark-test", "iss": "https://securetoken.google.com/pharma-spark-test", "firebase": {"sign_in_provider": "anonymous"}},
])
def test_production_verify_token_rejects_wrong_project_or_anonymous(monkeypatch, bad_claims):
    monkeypatch.setattr(auth_mod, "settings", _prod_settings)
    monkeypatch.setattr(
        auth_mod,
        "auth_client",
        lambda: SimpleNamespace(verify_id_token=lambda tok, check_revoked=True: bad_claims),
    )
    with pytest.raises(ApiError) as exc:
        auth_mod.verify_token("Bearer fake.jwt.token")
    assert exc.value.code == "invalid_token"


def test_production_active_actor_requires_verified_email(monkeypatch):
    monkeypatch.setattr(auth_mod, "settings", _prod_settings)
    profile = {
        "uid": "u1",
        "role": "manufacturer",
        "status": "active",
        "organizationId": "ORG-01",
        "_email_verified": False,
    }
    with pytest.raises(ApiError) as exc:
        auth_mod.active_actor(profile)
    assert exc.value.code == "email_unverified"


def test_production_verify_token_maps_revoked_and_disabled(monkeypatch):
    monkeypatch.setattr(auth_mod, "settings", _prod_settings)

    def _raise_revoked(tok, check_revoked=True):
        raise fb_auth.RevokedIdTokenError("revoked")

    monkeypatch.setattr(auth_mod, "auth_client", lambda: SimpleNamespace(verify_id_token=_raise_revoked))
    with pytest.raises(ApiError) as exc:
        auth_mod.verify_token("Bearer revoked.token")
    assert exc.value.code == "token_expired"
