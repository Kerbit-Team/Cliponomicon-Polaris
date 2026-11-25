import json
from typing import Any
from urllib.parse import urlencode
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from jose import JWTError, jwt

from app.modules.accounts.application.oidc_login import OidcAuthenticationError, OidcIdentity
from app.shared.infrastructure.logging import get_logger
from app.modules.accounts.public import OidcSettings


logger = get_logger(__name__)


class KeycloakOidcProvider:
    """OIDC sign-in against Keycloak (or any provider with the same endpoints).

    Why it exists:
        The configuration comes from the backoffice (``OidcSettings``) and is
        passed in on every request by ``accounts/wiring.py``, so a change applies
        without restarting.
    """

    def __init__(self, config: OidcSettings) -> None:
        self.config = config

    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        authorization_endpoint = _authorization_endpoint(self.config)
        query = urlencode(
            {
                "response_type": "code",
                "client_id": _required(self.config.client_id, "OIDC client ID"),
                "redirect_uri": redirect_uri,
                "scope": self.config.scope,
                "state": state,
            }
        )
        return f"{authorization_endpoint}?{query}"

    def authenticate(self, *, code: str, redirect_uri: str) -> OidcIdentity:
        tokens = self._exchange_code(code=code, redirect_uri=redirect_uri)
        id_token = tokens.get("id_token")
        access_token = tokens.get("access_token")
        token = id_token or access_token
        if not isinstance(token, str) or not token:
            raise OidcAuthenticationError("OIDC token response did not include a JWT")

        claims = self._decode_token(
            token,
            access_token=access_token if isinstance(id_token, str) else None,
        )
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject:
            raise OidcAuthenticationError("OIDC token did not include a subject")

        return OidcIdentity(
            subject=subject,
            name=_optional_string(claims.get("name")),
            email=_optional_string(claims.get("email")),
            groups=_groups_from_claims(claims),
        )

    def _exchange_code(self, *, code: str, redirect_uri: str) -> dict[str, Any]:
        data = urlencode(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": _required(self.config.client_id, "OIDC client ID"),
                "client_secret": _required(_secret(self.config.client_secret), "OIDC client secret"),
            }
        ).encode("utf-8")
        request = Request(
            _token_endpoint(self.config),
            data=data,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )

        try:
            with urlopen(request, timeout=10) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            response_body = error.read().decode("utf-8", errors="replace")
            logger.warning(
                "OIDC token exchange failed status=%s reason=%s body=%s redirect_uri=%s",
                error.code,
                error.reason,
                response_body[:500],
                redirect_uri,
            )
            raise OidcAuthenticationError("OIDC token exchange failed") from error
        except Exception as error:
            raise OidcAuthenticationError("OIDC token exchange failed") from error

        if not isinstance(payload, dict):
            raise OidcAuthenticationError("OIDC token response was invalid")

        return payload

    def _decode_token(
        self,
        token: str,
        *,
        access_token: str | None = None,
    ) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
            key = self._jwks_key(header.get("kid"))
            return jwt.decode(
                token,
                key,
                algorithms=[header.get("alg", "RS256")],
                audience=self.config.client_id,
                issuer=_issuer_url(self.config),
                access_token=access_token,
            )
        except JWTError as error:
            logger.warning(
                "OIDC token validation failed error_type=%s reason=%s",
                type(error).__name__,
                str(error),
            )
            raise OidcAuthenticationError("OIDC token validation failed") from error

    def _jwks_key(self, kid: str | None) -> dict[str, Any]:
        try:
            with urlopen(_jwks_uri(self.config), timeout=10) as response:
                jwks = json.loads(response.read().decode("utf-8"))
        except Exception as error:
            raise OidcAuthenticationError("OIDC JWKS lookup failed") from error

        keys = jwks.get("keys") if isinstance(jwks, dict) else None
        if not isinstance(keys, list):
            raise OidcAuthenticationError("OIDC JWKS response was invalid")

        for key in keys:
            if isinstance(key, dict) and (kid is None or key.get("kid") == kid):
                return key

        raise OidcAuthenticationError("OIDC signing key was not found")


def _groups_from_claims(claims: dict[str, Any]) -> list[str]:
    groups = claims.get("groups", [])
    if not isinstance(groups, list):
        return []

    return [str(group) for group in groups if str(group).strip()]


def _optional_string(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _required(value: str | None, name: str) -> str:
    if value is None or not value.strip():
        raise OidcAuthenticationError(f"{name} is not configured")
    return value


def _secret(value) -> str | None:
    return value.get_secret_value() if value is not None else None


def _issuer_url(config: OidcSettings) -> str:
    return _required(config.issuer_url, "OIDC issuer").rstrip("/")


def _authorization_endpoint(config: OidcSettings) -> str:
    if config.authorization_endpoint:
        return config.authorization_endpoint
    return f"{_issuer_url(config)}/protocol/openid-connect/auth"


def _token_endpoint(config: OidcSettings) -> str:
    if config.token_endpoint:
        return config.token_endpoint
    return f"{_issuer_url(config)}/protocol/openid-connect/token"


def _jwks_uri(config: OidcSettings) -> str:
    if config.jwks_uri:
        return config.jwks_uri
    return f"{_issuer_url(config)}/protocol/openid-connect/certs"
