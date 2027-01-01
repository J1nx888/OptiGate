"""Wrong admin passwords, counted per address and, across every address, for
the one admin account (internal #463): a LAN device can take as many addresses as
it likes, so the per-address limit alone allowed unlimited guessing. The
captive portal limits its kids' accounts the same way (internal #79).

A browser that has signed in before (webapi/known_browser.py) isn't kept out
by the account limit: without that, any device at home could keep the admin
out for good by sending ten wrong passwords every 15 minutes. It has the same
limit of its own instead, so a copied cookie doesn't allow unlimited guessing
(internal #823)."""
from __future__ import annotations

import logging

from rate_limit import RateLimiter
from webapi.errors import ApiError

PER_ADDRESS_ATTEMPTS = 5
PER_ADDRESS_WINDOW_SECONDS = 60
ACCOUNT_ATTEMPTS = 10
ACCOUNT_WINDOW_SECONDS = 15 * 60
ADMIN_ACCOUNT = "admin"
BROWSER_KEY_PREFIX = "browser:"

log = logging.getLogger("dashboard.sign_in_limits")


class SignInAttempt:
    """One password check, already counted: say how it went."""

    def __init__(self, per_address: RateLimiter, account: RateLimiter, client_ip: str, account_attempts: int = 0,
                 browser_key: str | None = None) -> None:
        self._per_address = per_address
        self._account = account
        self._client_ip = client_ip
        # How many wrong guesses the account had with this one, 0 when it isn't counted there.
        self._account_attempts = account_attempts
        self._browser_key = browser_key

    def failed(self) -> bool:
        """True when this one locked the account."""
        return self._account_attempts == ACCOUNT_ATTEMPTS and self._account.is_limited(ADMIN_ACCOUNT)

    def succeeded(self) -> None:
        """Only this address starts over: an attacker's guesses still count while the admin signs in."""
        self._per_address.clear(self._client_ip)
        if self._account_attempts:
            self._account.release(ADMIN_ACCOUNT)
        if self._browser_key:
            self._account.release(self._browser_key)


class AdminSignInLimits:
    """Shared by the sign-in page and every "enter your admin password again" check."""

    def __init__(self, per_address: RateLimiter, account: RateLimiter) -> None:
        self._per_address = per_address
        self._account = account

    @classmethod
    def standard(cls) -> "AdminSignInLimits":
        return cls(
            RateLimiter(PER_ADDRESS_ATTEMPTS, PER_ADDRESS_WINDOW_SECONDS),
            RateLimiter(ACCOUNT_ATTEMPTS, ACCOUNT_WINDOW_SECONDS),
        )

    def refuse_if_limited(self, client_ip: str, *, known_browser: str | None = None) -> None:
        """Checked before the request body is read, so a refused attempt costs nothing. `known_browser` is
        KnownBrowser.identify()'s answer."""
        if self._account.is_limited(self._browser_key(known_browser) or ADMIN_ACCOUNT):
            raise self._account_refused(client_ip)
        if self._per_address.is_limited(client_ip):
            raise self._address_refused(client_ip)

    def start(self, client_ip: str, *, right_username: bool, known_browser: str | None = None) -> SignInAttempt:
        """Counts a guess before its password is checked, so guesses sent at the same moment can't all get
        through (internal #823). It counts against the account only when it named it: a stranger typing other
        names can't lock the admin out. A known browser's guess counts there too, so the lock and its alert
        still come."""
        if not self._per_address.try_acquire(client_ip):
            raise self._address_refused(client_ip)
        if not right_username:
            return SignInAttempt(self._per_address, self._account, client_ip)

        browser_key = self._browser_key(known_browser)
        attempts = self._account.try_acquire(browser_key or ADMIN_ACCOUNT)
        if not attempts:
            self._per_address.release(client_ip)
            raise self._account_refused(client_ip)

        if browser_key:
            attempts = self._account.record_failure(ADMIN_ACCOUNT)
        return SignInAttempt(self._per_address, self._account, client_ip, attempts, browser_key)

    @staticmethod
    def _browser_key(known_browser: str | None) -> str | None:
        return f"{BROWSER_KEY_PREFIX}{known_browser}" if known_browser else None

    @staticmethod
    def _account_refused(client_ip: str) -> ApiError:
        log.warning("admin password check from %s refused: too many wrong ones from every address", client_ip)
        return ApiError(
            429, "auth.account_rate_limited",
            "Too many wrong admin passwords. Wait 15 minutes, or sign in on a browser you've signed in on "
            "before.",
            headers={"Retry-After": str(ACCOUNT_WINDOW_SECONDS)},
        )

    @staticmethod
    def _address_refused(client_ip: str) -> ApiError:
        log.warning("admin password check from %s refused: too many wrong ones from this address", client_ip)
        return ApiError(
            429, "auth.rate_limited", "Too many failed login attempts. Wait a minute and try again.",
            headers={"Retry-After": str(PER_ADDRESS_WINDOW_SECONDS)},
        )
