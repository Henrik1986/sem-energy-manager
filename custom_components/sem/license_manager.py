"""SEM license API communication, local token storage and scheduling."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import aiohttp
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util


_LOGGER = logging.getLogger(__name__)

API_URL = (
    "https://sem-license-api.henrik-akerlund86."
    "workers.dev/validate"
)

JWT_ISSUER = "sem-license-api"
JWT_AUDIENCE = "sem-home-assistant"

LICENSE_CODE_ENTITY = "input_text.sem_user_access_code"

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=15)

STORE_VERSION = 1
STORE_KEY = "sem_license_manager"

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


class SemLicenseRejectedError(SemLicenseError):
    """Raised when the API explicitly rejects a license code."""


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
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as err:
        raise SemLicenseInvalidTokenError(f"invalid_{field}") from err

    if parsed.tzinfo is None:
        raise SemLicenseInvalidTokenError(f"invalid_{field}")

    return parsed.astimezone(timezone.utc)


def _parse_stored_datetime(value: Any) -> datetime | None:
    """Parse a persisted timestamp without trusting malformed storage data."""
    if not isinstance(value, str) or not value:
        return None

    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None

    if parsed.tzinfo is None:
        return None

    return parsed.astimezone(timezone.utc)


def _normalize_code(code: str) -> str:
    """Normalize a license code in the same way as the API."""
    return re.sub(r"[^A-Z0-9]", "", code.strip().upper())


def _fingerprint_code(code: str) -> str | None:
    """Return a one-way fingerprint for matching the cached token to a code."""
    normalized = _normalize_code(code)
    if not normalized:
        return None

    return hashlib.sha256(normalized.encode("ascii")).hexdigest()


class SemLicenseManager:
    """Validate licenses remotely and verify cached tokens locally.

    Cloudflare is contacted once per local calendar day at midnight, and
    immediately when the configured license code changes. The previously
    verified token remains usable during temporary API/network failures,
    but never beyond its own signed expiration time.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._session = async_get_clientsession(hass)
        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORE_VERSION,
            STORE_KEY,
        )

        self._result: LicenseValidationResult | None = None
        self._status = "not_configured"
        self._last_checked: datetime | None = None
        self._last_api_check: datetime | None = None
        self._last_error: str | None = None
        self._code_hash: str | None = None

        self._validation_lock = asyncio.Lock()
        self._listeners: set[Callable[[], None]] = set()
        self._unsubscribers: list[Callable[[], None]] = []
        self._started = False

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
            raise RuntimeError("SEM license key is not an RSA public key")

        if public_key.key_size != 2048:
            raise RuntimeError(
                "SEM license public key must be RSA 2048 bits"
            )

    @staticmethod
    def verify_token(token: str) -> LicenseValidationResult:
        """Verify an RS256 JWT and all required license claims."""
        if not isinstance(token, str) or not token:
            raise SemLicenseInvalidTokenError("missing_token")

        try:
            header = jwt.get_unverified_header(token)

            if header.get("alg") != "RS256":
                raise SemLicenseInvalidTokenError(
                    "unsupported_token_algorithm"
                )

            if header.get("typ") not in (None, "JWT"):
                raise SemLicenseInvalidTokenError("invalid_token_type")

            claims = jwt.decode(
                token,
                PUBLIC_KEY_PEM,
                algorithms=["RS256"],
                issuer=JWT_ISSUER,
                audience=JWT_AUDIENCE,
                leeway=0,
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
            raise SemLicenseInvalidTokenError("token_expired") from err
        except jwt.InvalidSignatureError as err:
            raise SemLicenseInvalidTokenError(
                "invalid_token_signature"
            ) from err
        except jwt.InvalidTokenError as err:
            raise SemLicenseInvalidTokenError("invalid_token") from err

        if claims.get("licensed") is not True:
            raise SemLicenseInvalidTokenError("license_not_granted")

        license_id = claims.get("sub")
        license_type = claims.get("license_type")

        if not isinstance(license_id, str) or not license_id:
            raise SemLicenseInvalidTokenError("invalid_license_id")

        if license_type not in ("trial", "annual"):
            raise SemLicenseInvalidTokenError("invalid_license_type")

        valid_until = _parse_utc_datetime(
            claims.get("license_valid_until"),
            "license_valid_until",
        )

        try:
            token_expires_at = datetime.fromtimestamp(
                claims["exp"],
                tz=timezone.utc,
            )
            issued_at = datetime.fromtimestamp(
                claims["iat"],
                tz=timezone.utc,
            )
        except (OverflowError, OSError, TypeError, ValueError) as err:
            raise SemLicenseInvalidTokenError(
                "invalid_token_timestamp"
            ) from err

        now = dt_util.utcnow()

        if valid_until <= now:
            raise SemLicenseInvalidTokenError("license_expired")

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

    @property
    def is_licensed(self) -> bool:
        """Return whether the cached, verified token is still valid."""
        if self._result is None:
            return False

        now = dt_util.utcnow()
        return (
            self._result.token_expires_at > now
            and self._result.valid_until > now
        )

    @property
    def status(self) -> str:
        """Return the current license status."""
        if self._result is not None and not self.is_licensed:
            return "expired"
        return self._status

    @property
    def license_type(self) -> str | None:
        """Return the verified license type."""
        return self._result.license_type if self.is_licensed else None

    @property
    def valid_until(self) -> datetime | None:
        """Return the license expiration time."""
        return self._result.valid_until if self._result else None

    @property
    def token_expires_at(self) -> datetime | None:
        """Return the cached token expiration time."""
        return self._result.token_expires_at if self._result else None

    @property
    def days_remaining(self) -> int:
        """Return whole local calendar days remaining on the license."""
        if not self.is_licensed or self._result is None:
            return 0

        local_expiry = dt_util.as_local(self._result.valid_until)
        return max((local_expiry.date() - dt_util.now().date()).days, 0)

    @property
    def last_checked(self) -> datetime | None:
        """Return when the token was last checked locally."""
        return self._last_checked

    @property
    def last_api_check(self) -> datetime | None:
        """Return when Cloudflare was last contacted."""
        return self._last_api_check

    @property
    def last_error(self) -> str | None:
        """Return the last validation error code, if any."""
        return self._last_error

    def async_add_listener(
        self,
        listener: Callable[[], None],
    ) -> Callable[[], None]:
        """Register a callback for license state changes."""
        self._listeners.add(listener)

        def remove_listener() -> None:
            self._listeners.discard(listener)

        return remove_listener

    @callback
    def _notify_listeners(self) -> None:
        """Notify registered listeners about a state update."""
        for listener in tuple(self._listeners):
            listener()

    def _get_license_code(self) -> str:
        """Read the license code from the configured input_text entity."""
        state = self._hass.states.get(LICENSE_CODE_ENTITY)
        if state is None or state.state in ("unknown", "unavailable"):
            return ""
        return state.state.strip()

    async def async_start(self) -> None:
        """Load cached token and start local and daily validation schedules."""
        if self._started:
            return

        self._started = True
        stored = await self._store.async_load()
        if not isinstance(stored, dict):
            stored = {}

        self._last_api_check = _parse_stored_datetime(
            stored.get("last_api_check")
        )

        code = self._get_license_code()
        current_hash = _fingerprint_code(code)
        stored_hash = stored.get("code_hash")
        self._code_hash = current_hash

        cached_token = stored.get("token")
        same_code = (
            current_hash is not None
            and stored_hash == current_hash
        )
        cache_has_token = (
            same_code
            and isinstance(cached_token, str)
            and bool(cached_token)
        )

        if not code:
            self._result = None
            self._status = "not_configured"
            self._last_error = None
            self._last_api_check = None
            await self._save_cache()
        elif cache_has_token:
            try:
                self._result = self.verify_token(cached_token)
                self._status = (
                    "offline_valid"
                    if stored.get("status") == "offline_valid"
                    else "active"
                )
                self._last_error = stored.get("last_error")
            except SemLicenseInvalidTokenError as err:
                self._result = None
                self._status = (
                    "expired"
                    if err.code in ("token_expired", "license_expired")
                    else "invalid"
                )
                self._last_error = err.code
                await self._save_cache()
        else:
            # A changed code must never inherit the previous code's token.
            self._result = None
            stored_status = stored.get("status")
            self._status = (
                stored_status
                if same_code
                and stored_status in (
                    "pending",
                    "invalid",
                    "expired",
                    "unavailable",
                    "not_configured",
                )
                else "pending"
            )
            self._last_error = (
                stored.get("last_error") if same_code else None
            )
            if not same_code:
                self._last_api_check = None
            await self._save_cache()

        self._last_checked = dt_util.utcnow()

        self._unsubscribers.append(
            async_track_state_change_event(
                self._hass,
                [LICENSE_CODE_ENTITY],
                self._handle_code_state_change,
            )
        )
        self._unsubscribers.append(
            async_track_time_change(
                self._hass,
                self._async_handle_hourly_check,
                minute=0,
                second=0,
            )
        )
        self._unsubscribers.append(
            async_track_time_change(
                self._hass,
                self._async_handle_midnight_check,
                hour=0,
                minute=0,
                second=0,
            )
        )

        self._notify_listeners()

        # Retry a request that was interrupted by a Home Assistant restart.
        # Otherwise, contact Cloudflare only for a changed code or a missed
        # daily check. A code rejected earlier today is not retried on restart.
        interrupted_request = (
            same_code
            and stored.get("status") == "pending"
            and not cache_has_token
        )
        if code and (
            not same_code
            or not self._api_was_checked_today()
            or interrupted_request
        ):
            await self._async_validate_current_code(code)

    async def async_stop(self) -> None:
        """Stop schedules and remove state listeners."""
        for unsubscribe in self._unsubscribers:
            unsubscribe()

        self._unsubscribers.clear()
        self._listeners.clear()
        self._started = False

    @callback
    def _handle_code_state_change(self, event) -> None:
        """Validate immediately when the user changes the license code."""
        new_state = event.data.get("new_state")
        code = (
            new_state.state.strip()
            if new_state is not None
            and new_state.state not in ("unknown", "unavailable")
            else ""
        )
        self._hass.async_create_task(
            self.async_handle_code_change(code)
        )

    async def async_handle_code_change(self, code: str) -> None:
        """Invalidate any previous code's cache and validate the new code."""
        code = code.strip()
        new_hash = _fingerprint_code(code)

        async with self._validation_lock:
            if new_hash == self._code_hash:
                return

            self._code_hash = new_hash
            self._result = None
            self._last_error = None
            self._last_api_check = None
            self._last_checked = dt_util.utcnow()
            self._status = "pending" if code else "not_configured"

            # Clear the old token immediately when the code changes.
            await self._save_cache()
            self._notify_listeners()

        if code:
            await self._async_validate_current_code(code)

    @callback
    def _async_handle_hourly_check(self, _now: datetime) -> None:
        """Run a local token check every hour without contacting Cloudflare."""
        self._hass.async_create_task(self.async_check_local())

    @callback
    def _async_handle_midnight_check(self, now: datetime) -> None:
        """Refresh the license with Cloudflare at local midnight."""
        self._hass.async_create_task(
            self.async_daily_refresh(now.date().isoformat())
        )

    def _api_was_checked_today(self) -> bool:
        """Return whether Cloudflare has already been contacted today."""
        if self._last_api_check is None:
            return False

        last_local = dt_util.as_local(self._last_api_check)
        return last_local.date() == dt_util.now().date()

    async def async_check_local(self) -> None:
        """Re-verify the cached token locally; never make an API request."""
        async with self._validation_lock:
            now = dt_util.utcnow()
            code = self._get_license_code()
            current_hash = _fingerprint_code(code)

            if current_hash != self._code_hash:
                # Recover from a missed state event without reusing an old token.
                self._code_hash = current_hash
                self._result = None
                self._status = "pending" if code else "not_configured"
                self._last_error = None
                self._last_api_check = None
                await self._save_cache()
                self._notify_listeners()
                if code:
                    self._hass.async_create_task(
                        self._async_validate_current_code(code)
                    )
                return

            if self._result is not None:
                try:
                    self._result = self.verify_token(self._result.token)
                    if self._status not in ("offline_valid",):
                        self._status = "active"
                except SemLicenseInvalidTokenError as err:
                    self._result = None
                    self._status = (
                        "expired" if err.code in ("token_expired", "license_expired")
                        else "invalid"
                    )
                    self._last_error = err.code
                    await self._save_cache()

            self._last_checked = now
            self._notify_listeners()

    async def async_daily_refresh(self, local_date: str | None = None) -> None:
        """Call Cloudflare once per local calendar day."""
        if self._api_was_checked_today():
            return

        code = self._get_license_code()
        if not code:
            return

        # local_date is supplied by the midnight scheduler for clarity;
        # the last-check timestamp remains the source of truth.
        del local_date
        await self._async_validate_current_code(code)

    async def _async_validate_current_code(self, code: str) -> None:
        """Validate the current code and persist the new signed token."""
        code = code.strip()
        expected_hash = _fingerprint_code(code)

        if expected_hash is None:
            return

        async with self._validation_lock:
            current_code = self._get_license_code()
            if _fingerprint_code(current_code) != expected_hash:
                return

            self._code_hash = expected_hash
            self._last_api_check = dt_util.utcnow()

            # Persist the attempt time before the request, preventing repeated
            # requests after a restart during a failed midnight refresh.
            await self._save_cache()

            try:
                result = await self.async_validate(code)

            except SemLicenseConnectionError as err:
                self._last_error = err.code
                if self.is_licensed:
                    self._status = "offline_valid"
                else:
                    self._result = None
                    self._status = "unavailable"
                self._last_checked = dt_util.utcnow()
                await self._save_cache()
                self._notify_listeners()
                _LOGGER.warning(
                    "SEM license API unavailable; cached token status: %s",
                    self._status,
                )
                return

            except SemLicenseRejectedError as err:
                self._result = None
                self._last_error = err.code
                self._status = (
                    "expired"
                    if err.code in ("license_expired", "license_not_yet_valid")
                    else "invalid"
                )
                self._last_checked = dt_util.utcnow()
                await self._save_cache()
                self._notify_listeners()
                _LOGGER.warning("SEM license rejected: %s", err.code)
                return

            except SemLicenseError as err:
                self._result = None
                self._last_error = err.code
                self._status = "invalid"
                self._last_checked = dt_util.utcnow()
                await self._save_cache()
                self._notify_listeners()
                _LOGGER.warning("SEM license validation failed: %s", err.code)
                return

            # Do not save a response for a code that changed while the request
            # was in flight.
            if _fingerprint_code(self._get_license_code()) != expected_hash:
                return

            self._result = result
            self._status = "active"
            self._last_error = None
            self._last_checked = dt_util.utcnow()
            await self._save_cache()
            self._notify_listeners()

    async def _save_cache(self) -> None:
        """Persist only the token, code fingerprint and check timestamps."""
        data: dict[str, Any] = {
            "code_hash": self._code_hash,
            "last_api_check": (
                self._last_api_check.isoformat()
                if self._last_api_check
                else None
            ),
            "status": self._status,
            "last_error": self._last_error,
        }

        if self._result is not None:
            data["token"] = self._result.token

        await self._store.async_save(data)

    async def async_validate(
        self,
        license_code: str,
    ) -> LicenseValidationResult:
        """Validate a license code through Cloudflare."""
        if not isinstance(license_code, str) or not license_code.strip():
            raise SemLicenseRejectedError("missing_license_code")

        normalized_code = _normalize_code(license_code)

        if not re.fullmatch(r"SEM[A-F0-9]{40}", normalized_code):
            raise SemLicenseRejectedError("invalid_license_code_format")

        try:
            async with self._session.post(
                API_URL,
                json={"code": license_code.strip()},
                timeout=REQUEST_TIMEOUT,
            ) as response:
                data = await response.json(content_type=None)
                status_code = response.status

        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise SemLicenseConnectionError(
                "license_api_unavailable"
            ) from err
        except (ValueError, UnicodeDecodeError) as err:
            raise SemLicenseConnectionError(
                "invalid_license_api_response"
            ) from err

        if not isinstance(data, dict):
            raise SemLicenseConnectionError(
                "invalid_license_api_response"
            )

        if status_code in (400, 401, 403):
            error_code = data.get("error")
            if not isinstance(error_code, str):
                error_code = f"license_api_http_{status_code}"
            raise SemLicenseRejectedError(error_code)

        if status_code != 200:
            raise SemLicenseConnectionError(
                f"license_api_http_{status_code}"
            )

        if data.get("valid") is not True or data.get("licensed") is not True:
            error_code = data.get("error")
            if not isinstance(error_code, str):
                error_code = "license_not_valid"
            raise SemLicenseRejectedError(error_code)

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
            raise SemLicenseInvalidTokenError("license_type_mismatch")

        if response_valid_until != result.valid_until:
            raise SemLicenseInvalidTokenError("license_expiry_mismatch")

        if abs(
            (response_token_expiry - result.token_expires_at).total_seconds()
        ) > 1:
            raise SemLicenseInvalidTokenError("token_expiry_mismatch")

        return result
