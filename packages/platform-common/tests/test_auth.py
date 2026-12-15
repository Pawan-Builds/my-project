from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException

import platform_common.auth as auth


@pytest.fixture()
def signing_keys(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    monkeypatch.setenv("OIDC_ISSUER", "https://identity.example.test/realms/byoc")
    monkeypatch.setenv("OIDC_JWKS_URL", "https://identity.example.test/realms/byoc/protocol/openid-connect/certs")
    monkeypatch.setenv("OIDC_CLIENT_ID", "byoc-dashboard")

    class FakeJwksClient:
        def get_signing_key_from_jwt(self, _token):
            return SimpleNamespace(key=public_key)

    monkeypatch.setattr(auth, "_jwks_client", lambda _url: FakeJwksClient())
    return private_key


def make_token(private_key, *, azp="byoc-dashboard", issuer="https://identity.example.test/realms/byoc"):
    now = datetime.now(timezone.utc)
    claims = {
        "iss": issuer,
        "sub": "keycloak-user-123",
        "azp": azp,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "email": "founder@example.test",
    }
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "test-key"})


def test_valid_oidc_token_is_verified_and_subject_returned(signing_keys):
    token = make_token(signing_keys)
    claims = auth.verify_access_token(token)
    assert claims["sub"] == "keycloak-user-123"
    assert claims["email"] == "founder@example.test"


def test_token_from_different_client_is_rejected(signing_keys):
    token = make_token(signing_keys, azp="some-other-client")
    with pytest.raises(HTTPException) as error:
        auth.verify_access_token(token)
    assert error.value.status_code == 401


def test_token_from_wrong_issuer_is_rejected(signing_keys):
    token = make_token(signing_keys, issuer="https://attacker.example.test/realms/byoc")
    with pytest.raises(HTTPException) as error:
        auth.verify_access_token(token)
    assert error.value.status_code == 401


def test_expired_token_is_logged_without_logging_the_token(signing_keys, caplog):
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "iss": "https://identity.example.test/realms/byoc",
            "sub": "keycloak-user-123",
            "azp": "byoc-dashboard",
            "iat": now - timedelta(minutes=10),
            "exp": now - timedelta(minutes=1),
        },
        signing_keys,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    with pytest.raises(HTTPException) as error:
        with caplog.at_level("WARNING", logger="platform_common.auth"):
            auth.verify_access_token(token)
    assert error.value.status_code == 401
    assert "expired_signature" in caplog.text
    assert token not in caplog.text


def test_wrong_issuer_is_logged_as_configuration_diagnostic(signing_keys, caplog):
    token = make_token(signing_keys, issuer="https://wrong.example.test/realms/byoc")
    with pytest.raises(HTTPException) as error:
        with caplog.at_level("WARNING", logger="platform_common.auth"):
            auth.verify_access_token(token)
    assert error.value.status_code == 401
    assert "issuer_mismatch" in caplog.text
    assert token not in caplog.text


def test_missing_required_claim_logs_only_claim_name(signing_keys, caplog):
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "iss": "https://identity.example.test/realms/byoc",
            "sub": "keycloak-user-123",
            "azp": "byoc-dashboard",
            # Deliberately omit iat to verify safe diagnostic logging.
            "exp": now + timedelta(minutes=5),
        },
        signing_keys,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    with pytest.raises(HTTPException) as error:
        with caplog.at_level("WARNING", logger="platform_common.auth"):
            auth.verify_access_token(token)
    assert error.value.status_code == 401
    assert "missing_required_claim claim=iat" in caplog.text
    assert token not in caplog.text

