"""SEM license API communication and JWT verification."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import aiohttp
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession


API_URL = (
    "https://sem-license-api.henrik-akerlund86."
    "workers.dev/validate"
)

JWT_ISSUER = "sem-license-api"
JWT_AUDIENCE = "sem-home-assistant"

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=15)


PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEA0eVo3lh+WR02U69Dkkbi
AMuzdddcos8gPAD8DwctP+Z5FTC+ieMBN2371PF7YeVHR+mQBpjhFlBJEfMP6Vx9
JBn27zR4ESu/IEsr/tqNjJAvnD5pNNzJfbaLy28PoNmovUYi/3WDc2MGUk/1zeFm
b9rwZgnOQJJR82Fcxi5Yec2Te052EbtklD3IVl5cLix38yPtT+nk1lMzzCvfHdgF
M77XXhava8Q0K4uMxAuIeYuwErkQRS0zfMLYXkU4Eh345ktYsEtt35ZuThMdesLt
gCdPBo9jwZmjBG/IJkii1slJ7ni+seOUvEj9f1EljoZBhoChbQK7wOlTrlq7Cyn+
SQIDAQAB
-----END PUBLIC KEY-----"""


class SemLicenseError(Exception):
    """Base exception for license validation failures."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class SemLicenseConnectionError(SemLicenseError):
    """Raised when the license API cannot be reached."""


class SemLicenseInvalidTokenError(SemLicenseError):
    """Raised when a license token cannot be verified."""


@dataclass(frozen=True, slots=True)
class LicenseValidationResult:
    """Verified license information."""

    token: str
    license_id: str
    license_type: str
    valid_until: datetime
    token_expires_at: datetime
    issued_at: datetime


def _parse_utc_datetime(value: Any, field: str) -> datetime:
    """Parse an ISO-8601 timestamp."""
    if not isinstance(value, str):
        raise SemLicenseInvalidTokenError(f"invalid_{field}")

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )
    except ValueError as err:
        raise SemLicenseInvalidTokenError(
            f"invalid_{field}"
        ) from err

    if parsed.tzinfo is None:
        raise SemLicenseInvalidTokenError(f"invalid_{field}")

    return parsed.astimezone(timezone.utc)


class SemLicenseManager:
    """Communicate with and verify the SEM license API."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._session = async_get_clientsession(hass)
        self._verify_public_key()

    @staticmethod
    def _verify_public_key() -> None:
        """Check that the embedded public key is valid RSA 2048."""

        try:
            public_key = serialization.load_pem_public_key(
                PUBLIC_KEY_PEM.encode("ascii")
            )
        except (ValueError, TypeError) as err:
            raise RuntimeError(
                "SEM license public key could not be loaded"
            ) from err

        if not isinstance(public_key, rsa.RSAPublicKey):
            raise RuntimeError(
                "SEM license key is not an RSA public key"
            )

        if public_key.key_size != 2048:
            raise RuntimeError(
                "SEM license public key must be RSA 2048 bits"
            )

    @staticmethod
    def verify_token(token: str) -> LicenseValidationResult:
        """Verify an RS256 JWT and its license claims."""

        if not isinstance(token, str) or not token:
            raise SemLicenseInvalidTokenError("missing_token")

        try:
            header = jwt.get_unverified_header(token)

            if header.get("alg") != "RS256":
                raise SemLicenseInvalidTokenError(
                    "unsupported_token_algorithm"
                )

            if header.get("typ") not in (None, "JWT"):
                raise SemLicenseInvalidTokenError(
                    "invalid_token_type"
                )

            claims = jwt.decode(
                token,
                PUBLIC_KEY_PEM,
                algorithms=["RS256"],
                issuer=JWT_ISSUER,
                audience=JWT_AUDIENCE,
                leeway=60,
                options={
                    "require": [
                        "iss",
                        "aud",
                        "sub",
                        "iat",
                        "exp",
                        "licensed",
                        "license_type",
                        "license_valid_until",
                    ]
                },
            )

        except SemLicenseInvalidTokenError:
            raise

        except jwt.ExpiredSignatureError as err:
            raise SemLicenseInvalidTokenError(
                "token_expired"
            ) from err

        except jwt.InvalidSignatureError as err:
            raise SemLicenseInvalidTokenError(
                "invalid_token_signature"
            ) from err

        except jwt.InvalidTokenError as err:
            raise SemLicenseInvalidTokenError(
                "invalid_token"
            ) from err

        if claims.get("licensed") is not True:
            raise SemLicenseInvalidTokenError(
                "license_not_granted"
            )

        license_id = claims.get("sub")
        license_type = claims.get("license_type")

        if not isinstance(license_id, str) or not license_id:
            raise SemLicenseInvalidTokenError(
                "invalid_license_id"
            )

        if license_type not in ("trial", "annual"):
            raise SemLicenseInvalidTokenError(
                "invalid_license_type"
            )

        valid_until = _parse_utc_datetime(
            claims.get("license_valid_until"),
            "license_valid_until",
        )

        token_expires_at = datetime.fromtimestamp(
            claims["exp"],
            tz=timezone.utc,
        )

        issued_at = datetime.fromtimestamp(
            claims["iat"],
            tz=timezone.utc,
        )

        now = datetime.now(timezone.utc)

        if valid_until <= now:
            raise SemLicenseInvalidTokenError(
                "license_expired"
            )

        if token_expires_at > valid_until:
            raise SemLicenseInvalidTokenError(
                "token_exceeds_license_expiry"
            )

        return LicenseValidationResult(
            token=token,
            license_id=license_id,
            license_type=license_type,
            valid_until=valid_until,
            token_expires_at=token_expires_at,
            issued_at=issued_at,
        )

    async def async_validate(
        self,
        license_code: str,
    ) -> LicenseValidationResult:
        """Validate a license code through Cloudflare."""

        if not isinstance(license_code, str) or not license_code.strip():
            raise SemLicenseError("missing_license_code")

        normalized_code = re.sub(
            r"[^A-Z0-9]",
            "",
            license_code.strip().upper(),
        )

        if not re.fullmatch(
            r"SEM[A-F0-9]{40}",
            normalized_code,
        ):
            raise SemLicenseError(
                "invalid_license_code_format"
            )

        try:
            async with self._session.post(
                API_URL,
                json={"code": license_code.strip()},
                timeout=REQUEST_TIMEOUT,
            ) as response:
                data = await response.json(content_type=None)

        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SemLicenseConnectionError(
                "license_api_unavailable"
            ) from err

        except (ValueError, UnicodeDecodeError) as err:
            raise SemLicenseError(
                "invalid_license_api_response"
            ) from err

        if not isinstance(data, dict):
            raise SemLicenseError(
                "invalid_license_api_response"
            )

        if response.status != 200:
            error_code = data.get("error")

            if not isinstance(error_code, str):
                error_code = f"license_api_http_{response.status}"

            raise SemLicenseError(error_code)

        if (
            data.get("valid") is not True
            or data.get("licensed") is not True
        ):
            error_code = data.get("error")

            if not isinstance(error_code, str):
                error_code = "license_not_valid"

            raise SemLicenseError(error_code)

        token = data.get("token")
        result = self.verify_token(token)

        response_license_type = data.get("license_type")

        response_valid_until = _parse_utc_datetime(
            data.get("valid_until"),
            "api_valid_until",
        )

        response_token_expiry = _parse_utc_datetime(
            data.get("token_expires_at"),
            "api_token_expires_at",
        )

        if response_license_type != result.license_type:
            raise SemLicenseInvalidTokenError(
                "license_type_mismatch"
            )

        if response_valid_until != result.valid_until:
            raise SemLicenseInvalidTokenError(
                "license_expiry_mismatch"
            )

        if abs(
            (
                response_token_expiry
                - result.token_expires_at
            ).total_seconds()
        ) > 1:
            raise SemLicenseInvalidTokenError(
                "token_expiry_mismatch"
            )

        return result
