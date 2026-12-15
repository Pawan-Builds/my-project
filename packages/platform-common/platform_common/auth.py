from __future__ import annotations

import logging
import os
from functools import lru_cache
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

_bearer = HTTPBearer(auto_error=False)
_logger = logging.getLogger(__name__)


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    # PyJWKClient caches fetched keys. Keep the URL fixed by trusted service config.
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=300, timeout=5)


def verify_access_token(token: str) -> dict[str, Any]:
    issuer = os.getenv("OIDC_ISSUER", "http://localhost:8088/realms/byoc-local")
    jwks_url = os.getenv(
        "OIDC_JWKS_URL",
        "http://keycloak:8080/realms/byoc-local/protocol/openid-connect/certs",
    )
    expected_client = os.getenv("OIDC_CLIENT_ID", "byoc-dashboard")
    try:
        signing_key = _jwks_client(jwks_url).get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=issuer,
            options={
                "verify_aud": False,
                "require": ["exp", "iat", "iss", "sub"],
            },
        )
    except jwt.ExpiredSignatureError as exc:
        _logger.warning("OIDC access token rejected: expired_signature")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.MissingRequiredClaimError as exc:
        # The claim name is safe diagnostic metadata; never log the token or its values.
        missing_claim = str(getattr(exc, "claim", "unknown"))[:64]
        _logger.warning("OIDC access token rejected: missing_required_claim claim=%s", missing_claim)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.InvalidIssuerError as exc:
        _logger.warning("OIDC access token rejected: issuer_mismatch")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.PyJWKClientError as exc:
        _logger.error("OIDC access token rejected: jwks_lookup_failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity verification is temporarily unavailable",
            headers={"Retry-After": "5"},
        ) from exc
    except jwt.InvalidTokenError as exc:
        _logger.warning("OIDC access token rejected: invalid_token (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except Exception as exc:
        # Never log the supplied token or send verifier/network details to callers.
        _logger.error("OIDC access token rejected: verifier_error (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity verification is temporarily unavailable",
            headers={"Retry-After": "5"},
        ) from exc

    if claims.get("azp") != expected_client:
        _logger.warning("OIDC access token rejected: authorized_party_mismatch")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token was not issued to this application",
            headers={"WWW-Authenticate": "Bearer"},
        )
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has no subject",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return claims


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict[str, Any]:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in is required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return verify_access_token(credentials.credentials)
