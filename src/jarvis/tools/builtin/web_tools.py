"""Live weather (Open-Meteo) and SSRF-hardened webpage reader tools."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from jarvis.config.settings import ToolsConfig
from jarvis.security.tiers import RiskTier
from jarvis.tools.base import (
    BaseTool,
    ToolResult,
    frame_untrusted_external_text,
    sanitize_untrusted_text,
)

_OPEN_METEO_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_DDG_HTML_URL = "https://html.duckduckgo.com/html/"
_DDG_LITE_URL = "https://lite.duckduckgo.com/lite/"
_MAX_WEBPAGE_BYTES = 2 * 1024 * 1024
_MAX_REDIRECTS = 4

_WMO_WEATHER_CODES: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with hail",
    99: "Severe thunderstorm with hail",
}

HttpClientFactory = Callable[[float], httpx.AsyncClient]
HostResolver = Callable[[str, int], Awaitable[list[str]]]


def _default_client_factory(timeout_seconds: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout_seconds),
        headers={"User-Agent": "JARVIS-v1/0.1 (+https://local.jarvis.assistant)"},
    )


def _is_public_ip_address(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str.split("%")[0])
    except ValueError:
        return False
    return bool(
        ip.is_global
        and not (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    )


def validate_public_http_url_syntax(raw_url: str) -> str | None:
    """Validate URL syntax and reject local/private literals before network calls."""
    cleaned = raw_url.strip()
    if not cleaned:
        return "URL cannot be empty."
    if any(ch.isspace() for ch in cleaned):
        return "URL must not contain whitespace."
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return "Only public http:// or https:// URLs are allowed."

    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "ip6-localhost"} or host.endswith(
        (".local", ".internal", ".localhost")
    ):
        return f"Access to local/internal host '{host}' is blocked."

    try:
        ipaddress.ip_address(host.split("%")[0])
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False

    if is_ip_literal and not _is_public_ip_address(host):
        return f"Access to private or non-public IP '{host}' is blocked."
    return None


def sanitize_bounded_text(text: str, *, max_len: int = 4000) -> str:
    """Slice text to `max_len` and escape prompt-injection delimiters."""
    return sanitize_untrusted_text(text[:max_len])


async def verify_http_url_safety(
    url: str,
    *,
    allow_local: bool = False,
    host_resolver: HostResolver | None = None,
) -> str | None:
    """Validate HTTP(S) URL syntax & DNS resolution, blocking metadata IPs always."""
    cleaned = url.strip()
    if not cleaned:
        return "URL cannot be empty."
    if any(ch.isspace() for ch in cleaned):
        return "URL must not contain whitespace."
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return "Only http:// or https:// URLs are allowed."

    host = parsed.hostname.lower().rstrip(".")
    # Always block link-local / cloud metadata endpoints even when allow_local=True.
    if host.startswith("169.254.") or host in {"metadata.google.internal", "100.100.100.200"}:
        return f"Access to metadata host '{host}' is blocked."

    resolver = host_resolver or _default_host_resolver
    if not allow_local:
        return await _verify_resolved_public_host(cleaned, resolver)

    # Local dev allowed (localhost/private LAN), but still check DNS doesn't point to link-local.
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    with contextlib.suppress(OSError):
        for ip_str in await resolver(parsed.hostname, port):
            try:
                ip = ipaddress.ip_address(ip_str.split("%")[0])
                if ip.is_link_local:
                    return f"Access to link-local IP '{ip_str}' is blocked."
            except ValueError:
                continue
    return None


async def _default_host_resolver(hostname: str, port: int) -> list[str]:
    def _lookup() -> list[str]:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        ips: list[str] = []
        for item in infos:
            sockaddr = item[4]
            if sockaddr:
                ips.append(str(sockaddr[0]))
        return ips

    return await asyncio.to_thread(_lookup)


async def _verify_resolved_public_host(url: str, resolver: HostResolver) -> str | None:
    syntax_err = validate_public_http_url_syntax(url)
    if syntax_err is not None:
        return syntax_err
    parsed = urlparse(url)
    if parsed.hostname is None:
        return "URL must include a hostname."
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        ips = await resolver(parsed.hostname, port)
    except OSError as exc:
        return f"Could not resolve hostname '{parsed.hostname}': {exc}"
    if not ips:
        return f"No IP addresses resolved for '{parsed.hostname}'."
    for ip in ips:
        if not _is_public_ip_address(ip):
            return f"Host '{parsed.hostname}' resolved to blocked non-public IP '{ip}'."
    return None


class GetWeatherArgs(BaseModel):
    """Arguments accepted by get_weather."""

    location: str | None = Field(
        default=None,
        description=(
            "City or place name (e.g. 'Chennai', 'Bengaluru', 'London'). "
            "Omit to use configured default_location."
        ),
    )
    days: int = Field(
        default=1,
        ge=1,
        le=3,
        description="Number of forecast days to include (1-3).",
    )


class GetWeatherTool(BaseTool):
    """Fetches current weather and short forecast from Open-Meteo ($0, no API key)."""

    name = "get_weather"
    description = (
        "Get current weather and short daily forecast (temperature, feels-like, humidity, "
        "wind, rain probability) for a city using Open-Meteo."
    )
    risk_tier = RiskTier.SAFE
    args_schema = GetWeatherArgs

    def __init__(
        self,
        tools_config: ToolsConfig | None = None,
        client_factory: HttpClientFactory | None = None,
    ) -> None:
        cfg = tools_config or ToolsConfig()
        self._default_location = cfg.default_location
        self._timeout = cfg.weather_timeout_seconds
        self._client_factory = client_factory or _default_client_factory

    async def execute(self, args: GetWeatherArgs) -> ToolResult:
        query = (args.location or self._default_location or "").strip()
        if not query:
            return ToolResult(
                success=False,
                data={"needs_location": True},
                error=(
                    "No city specified and tools.default_location is unset. "
                    "Ask the user which city they want weather for."
                ),
            )

        try:
            async with self._client_factory(self._timeout) as client:
                geo_resp = await client.get(
                    _OPEN_METEO_GEOCODE_URL,
                    params={"name": query, "count": 1, "language": "en", "format": "json"},
                )
                geo_resp.raise_for_status()
                geo_data = geo_resp.json()
                results = geo_data.get("results") or []
                if not results:
                    return ToolResult(
                        success=False,
                        error=f"Could not find location '{query}' in Open-Meteo geocoding.",
                    )
                place = results[0]
                lat = float(place["latitude"])
                lon = float(place["longitude"])

                fc_resp = await client.get(
                    _OPEN_METEO_FORECAST_URL,
                    params={
                        "latitude": lat,
                        "longitude": lon,
                        "current": (
                            "temperature_2m,relative_humidity_2m,"
                            "apparent_temperature,weather_code,wind_speed_10m"
                        ),
                        "daily": (
                            "weather_code,temperature_2m_max,temperature_2m_min,"
                            "precipitation_probability_max"
                        ),
                        "forecast_days": args.days,
                        "timezone": "auto",
                    },
                )
                fc_resp.raise_for_status()
                fc_data = fc_resp.json()
        except Exception as exc:
            return ToolResult(success=False, error=f"Weather lookup failed: {exc}")

        current = fc_data.get("current") or {}
        daily = fc_data.get("daily") or {}
        code = int(current.get("weather_code", -1))

        forecast_days: list[dict[str, Any]] = []
        dates = daily.get("time") or []
        t_max = daily.get("temperature_2m_max") or []
        t_min = daily.get("temperature_2m_min") or []
        rain_p = daily.get("precipitation_probability_max") or []
        d_codes = daily.get("weather_code") or []

        for idx, date_str in enumerate(dates):
            d_code = int(d_codes[idx]) if idx < len(d_codes) and d_codes[idx] is not None else -1
            forecast_days.append(
                {
                    "date": date_str,
                    "condition": _WMO_WEATHER_CODES.get(d_code, f"Code {d_code}"),
                    "temp_max_c": t_max[idx] if idx < len(t_max) else None,
                    "temp_min_c": t_min[idx] if idx < len(t_min) else None,
                    "rain_probability_percent": rain_p[idx] if idx < len(rain_p) else None,
                }
            )

        resolved_name = ", ".join(
            part for part in (place.get("name"), place.get("admin1"), place.get("country")) if part
        )
        return ToolResult(
            success=True,
            data={
                "location": resolved_name or query,
                "timezone": fc_data.get("timezone", "auto"),
                "current": {
                    "temperature_c": current.get("temperature_2m"),
                    "feels_like_c": current.get("apparent_temperature"),
                    "humidity_percent": current.get("relative_humidity_2m"),
                    "wind_kmh": current.get("wind_speed_10m"),
                    "condition": _WMO_WEATHER_CODES.get(code, f"Code {code}"),
                },
                "forecast": forecast_days,
            },
        )


class FetchWebpageArgs(BaseModel):
    """Arguments accepted by fetch_webpage."""

    url: str = Field(min_length=8, description="Public http:// or https:// webpage URL to read.")
    max_chars: int = Field(
        default=4000,
        ge=200,
        le=20000,
        description="Maximum characters of extracted body text to return.",
    )


def _extract_readable_text(html_text: str, max_chars: int) -> tuple[str | None, str]:
    soup = BeautifulSoup(html_text, "html.parser")
    title = soup.title.string.strip() if soup.title and soup.title.string else None
    for tag in soup(["script", "style", "noscript", "svg", "nav", "footer", "header"]):
        tag.decompose()
    raw = soup.get_text(separator=" ", strip=True)
    collapsed = " ".join(raw.split())
    truncated = len(collapsed) > max_chars
    body = collapsed[:max_chars].rstrip()
    if truncated:
        body = f"{body}..."
    return title, body


class FetchWebpageTool(BaseTool):
    """Fetches and extracts clean readable text from a public webpage (SSRF-hardened)."""

    name = "fetch_webpage"
    description = (
        "Fetch and read the main text of a public http:// or https:// webpage URL "
        "so you can summarize or answer questions about its contents."
    )
    risk_tier = RiskTier.SAFE
    args_schema = FetchWebpageArgs

    def __init__(
        self,
        tools_config: ToolsConfig | None = None,
        client_factory: HttpClientFactory | None = None,
        host_resolver: HostResolver | None = None,
    ) -> None:
        cfg = tools_config or ToolsConfig()
        self._timeout = cfg.web_fetch_timeout_seconds
        self._max_chars_cap = cfg.webpage_max_chars
        self._client_factory = client_factory or _default_client_factory
        self._resolver = host_resolver or _default_host_resolver

    def validate_safety(self, args: FetchWebpageArgs) -> str | None:
        return validate_public_http_url_syntax(args.url)

    async def execute(self, args: FetchWebpageArgs) -> ToolResult:
        current_url = args.url.strip()
        char_limit = min(args.max_chars, self._max_chars_cap)

        try:
            async with self._client_factory(self._timeout) as client:
                response: httpx.Response | None = None
                for _ in range(_MAX_REDIRECTS + 1):
                    ssrf_err = await _verify_resolved_public_host(current_url, self._resolver)
                    if ssrf_err is not None:
                        return ToolResult(success=False, error=ssrf_err)

                    response = await client.get(current_url, follow_redirects=False)
                    if response.is_redirect and "location" in response.headers:
                        current_url = urljoin(current_url, response.headers["location"])
                        continue
                    break
                else:
                    return ToolResult(success=False, error="Too many HTTP redirects.")

                if response is None:
                    raise RuntimeError("No HTTP response received after redirect resolution.")
                response.raise_for_status()
                content_bytes = response.content[: _MAX_WEBPAGE_BYTES + 1]
                if len(content_bytes) > _MAX_WEBPAGE_BYTES:
                    content_bytes = content_bytes[:_MAX_WEBPAGE_BYTES]

                content_type = response.headers.get("content-type", "").lower()
                encoding = response.encoding or "utf-8"
                decoded = content_bytes.decode(encoding, errors="replace")
        except Exception as exc:
            return ToolResult(success=False, error=f"Failed to fetch webpage: {exc}")

        if "html" in content_type or "<html" in decoded[:512].lower():
            title, body = _extract_readable_text(decoded, max_chars=char_limit)
        else:
            title = None
            collapsed = " ".join(decoded.split())
            body = f"{collapsed[:char_limit]}..." if len(collapsed) > char_limit else collapsed

        return ToolResult(
            success=True,
            data={
                "url": current_url,
                "title": sanitize_untrusted_text(title) if title else None,
                "content": frame_untrusted_external_text(body, source=f"web:{current_url}"),
                "untrusted_external_content": True,
                "chars": len(body),
            },
        )


def _decode_ddg_href(raw_href: str) -> str:
    href = raw_href.strip()
    if href.startswith("//"):
        href = f"https:{href}"
    parsed = urlparse(href)
    if "duckduckgo.com" in (parsed.netloc or "") and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg")
        if uddg and uddg[0]:
            return unquote(uddg[0])
    return href


def _parse_ddg_html_results(html_text: str, max_results: int) -> list[dict[str, str]]:
    soup = BeautifulSoup(html_text, "html.parser")
    results: list[dict[str, str]] = []

    for block in soup.select("div.result"):
        link = block.select_one("a.result__a")
        if link is None:
            continue
        href = _decode_ddg_href(str(link.get("href") or ""))
        if not href.startswith(("http://", "https://")):
            continue
        title = " ".join(link.get_text(" ", strip=True).split())
        snippet_el = block.select_one("a.result__snippet, div.result__snippet")
        snippet = " ".join(snippet_el.get_text(" ", strip=True).split()) if snippet_el else ""
        if title:
            results.append({"title": title, "url": href, "snippet": snippet})
            if len(results) >= max_results:
                return results

    # Fallback layout for DuckDuckGo Lite
    for link in soup.select("a.result-link"):
        href = _decode_ddg_href(str(link.get("href") or ""))
        if not href.startswith(("http://", "https://")):
            continue
        title = " ".join(link.get_text(" ", strip=True).split())
        snippet = ""
        row = link.find_parent("tr")
        if row is not None:
            next_row = row.find_next_sibling("tr")
            if next_row is not None:
                snip_cell = next_row.select_one("td.result-snippet")
                if snip_cell is not None:
                    snippet = " ".join(snip_cell.get_text(" ", strip=True).split())
        if title:
            results.append({"title": title, "url": href, "snippet": snippet})
            if len(results) >= max_results:
                break
    return results


class WebSearchArgs(BaseModel):
    """Arguments accepted by web_search."""

    query: str = Field(min_length=1, description="Search query keywords.")
    max_results: int = Field(
        default=5,
        ge=1,
        le=10,
        description="Maximum number of search results to return (1-10).",
    )


class WebSearchTool(BaseTool):
    """Searches the public web via DuckDuckGo HTML/Lite ($0, no API key or billing)."""

    name = "web_search"
    description = (
        "Search the live web for current news, facts, documentation, or URLs ($0, no API key)."
    )
    risk_tier = RiskTier.SAFE
    args_schema = WebSearchArgs

    def __init__(
        self,
        tools_config: ToolsConfig | None = None,
        client_factory: HttpClientFactory | None = None,
    ) -> None:
        self._timeout = (tools_config or ToolsConfig()).web_fetch_timeout_seconds
        self._client_factory = client_factory or _default_client_factory

    async def execute(self, args: WebSearchArgs) -> ToolResult:
        query = args.query.strip()
        if not query:
            return ToolResult(success=False, error="Search query cannot be empty.")

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        }
        try:
            async with self._client_factory(self._timeout) as client:
                results: list[dict[str, str]] = []
                for endpoint in (_DDG_HTML_URL, _DDG_LITE_URL):
                    resp = await client.post(
                        endpoint,
                        data={"q": query, "kl": "wt-wt"},
                        headers=headers,
                        follow_redirects=True,
                    )
                    if resp.status_code >= 400:
                        continue
                    results = _parse_ddg_html_results(resp.text, args.max_results)
                    if results:
                        break
        except Exception as exc:
            return ToolResult(success=False, error=f"Web search failed: {exc}")

        safe_results = [
            {
                "title": sanitize_untrusted_text(item["title"]),
                "url": item["url"],
                "snippet": frame_untrusted_external_text(
                    item["snippet"], source=f"search:{item['url']}"
                )
                if item.get("snippet")
                else "",
            }
            for item in results
        ]

        return ToolResult(
            success=True,
            data={
                "query": query,
                "count": len(safe_results),
                "results": safe_results,
                "untrusted_external_content": True,
            },
        )
