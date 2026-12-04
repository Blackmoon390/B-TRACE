"""Shared HTTP client and explicit errors for public JSON APIs."""
from typing import Any, Dict, Optional
from urllib.parse import urljoin

import requests


class APIError(Exception):
    """Raised when a public API request fails or returns invalid JSON."""


class RateLimitError(APIError):
    """Raised when a public API indicates that its request limit was reached."""

    def __init__(self, message: str, retry_after: Optional[str] = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ResourceNotFoundError(APIError):
    """Raised when the requested public API resource does not exist."""


class JsonAPIClient:
    def __init__(
        self,
        base_url: str,
        headers: Optional[Dict[str, str]] = None,
        session: Optional[requests.Session] = None,
        timeout: int = 15,
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.headers = headers or {}
        self.session = session or requests.Session()
        self.timeout = timeout

    def get_json(self, path: str = "", params: Optional[Dict[str, Any]] = None) -> Any:
        cleaned_path = path.lstrip("/")
        if "://" in cleaned_path or cleaned_path.startswith("//"):
            raise APIError("Relative API path must not contain a URL scheme or host override.")
        url = urljoin(self.base_url, cleaned_path)
        if not url.startswith(self.base_url):
            raise APIError("Resolved API URL escaped configured base URL.")
        try:
            response = self.session.get(
                url, params=params, headers=self.headers, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise APIError("Request to %s failed: %s" % (url, exc)) from exc

        headers = getattr(response, "headers", {})
        status = response.status_code
        retry_after = headers.get("Retry-After")
        if status == 404:
            raise ResourceNotFoundError("API resource not found: %s" % url)
        if status == 429 or (
            status == 403
            and (headers.get("X-RateLimit-Remaining") == "0" or retry_after is not None)
        ):
            raise RateLimitError(
                "API rate limit reached for %s." % url,
                retry_after=retry_after or headers.get("X-RateLimit-Reset"),
            )
        if status < 200 or status >= 300:
            message = getattr(response, "text", "")
            raise APIError("API request failed with HTTP %s for %s: %s" % (status, url, message))
        if status == 204:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise APIError("API returned invalid JSON for %s." % url) from exc
