"""HTTP fetching of raw article HTML."""
from __future__ import annotations

import logging
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser
from abc import ABC, abstractmethod

import httpx

from ..exceptions import ArticleFetchError

logger = logging.getLogger(__name__)


class ArticleFetcher(ABC):
    """Fetches the raw HTML for a given URL."""

    @abstractmethod
    def fetch(self, url: str) -> str:
        """Return the raw HTML, or raise :class:`ArticleFetchError`."""


class HttpArticleFetcher(ArticleFetcher):
    """Synchronous HTTP fetcher built on httpx."""

    def __init__(
        self,
        timeout_seconds: float = 20.0,
        user_agent: str = "PensionAskUs/0.1",
        allowed_hosts: list[str] | None = None,
    ) -> None:
        self._robots = {}
        self._user_agent = user_agent
        self._allowed_hosts = set(allowed_hosts if allowed_hosts is not None else ["faq.nhsbsa.nhs.uk", "www.nhsbsa.nhs.uk"])
        self._client = httpx.Client(
            timeout=timeout_seconds,
            headers={"User-Agent": user_agent},
            follow_redirects=False,
            trust_env=False,
        )

    def fetch(self, url: str) -> str:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.hostname not in self._allowed_hosts
                or parsed.username or parsed.password or parsed.port not in (None, 443)):
            raise ArticleFetchError("Source URL is not allowed.")
        try:
            with self._client.stream("GET", url) as response:
                response.raise_for_status()
                if response.is_redirect:
                    raise ArticleFetchError("Source redirects are disabled; configure the final URL.")
                if "text/html" not in response.headers.get("content-type", "").lower():
                    raise ArticleFetchError("Source must be HTML.")
                content = bytearray()
                for block in response.iter_bytes():
                    content.extend(block)
                    if len(content) > 2_000_000:
                        raise ArticleFetchError("Source exceeds the 2 MB limit.")
                return content.decode(response.encoding or "utf-8", errors="replace")
        except httpx.HTTPError as exc:
            raise ArticleFetchError(
                f"Failed to fetch article from {url}",
                details={"url": url, "cause": str(exc)},
            ) from exc

    def can_fetch(self, url: str) -> bool:
        host = urlsplit(url).hostname
        if host not in self._allowed_hosts:
            return False
        if host not in self._robots:
            try:
                response = self._client.get("https://" + host + "/robots.txt")
                parser = RobotFileParser()
                if response.status_code == 404:
                    parser.parse([])
                elif response.status_code == 200 and len(response.content) <= 200_000:
                    parser.parse(response.text.splitlines())
                else:
                    return False
                self._robots[host] = parser
            except httpx.HTTPError:
                return False
        return self._robots[host].can_fetch(self._user_agent, url)

    def close(self) -> None:
        self._client.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass
