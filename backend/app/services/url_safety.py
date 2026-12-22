"""SSRF-safe URL normalization, IP/DNS validation, and bounded HTTP fetching."""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

MAX_HTML_BYTES = 2 * 1024 * 1024  # 2 MB decoded limit per PRD §4.1
MAX_PDF_BYTES = 20 * 1024 * 1024  # 20 MB default PDF streaming limit
MAX_REDIRECTS = 5
ALLOWED_SCHEMES = {"http", "https"}
ALLOWED_PORTS = {80, 443}
ALLOWED_CONTENT_TYPES = {
    "text/html",
    "application/xhtml+xml",
    "text/plain",
    "application/pdf",
}


class UnsafeUrlError(ValueError):
    """Raised when a URL fails normalization, scheme, port, or public-IP checks."""


class FetchLimitError(RuntimeError):
    """Raised when fetch size, redirects, or content type exceed safe boundaries."""


@dataclass(frozen=True)
class SafeFetchResult:
    requested_url: str
    final_url: str
    status_code: int
    content_type: str
    text: str
    truncated: bool
    raw_bytes: bytes = b""


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Return True for loopback, private, link-local, reserved, multicast, or CGNAT IPs."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return True

    if isinstance(ip_obj, ipaddress.IPv4Address):
        cgnat = ipaddress.IPv4Network("100.64.0.0/10")
        if ip_obj in cgnat:
            return True
    return False


def normalize_and_validate_url(raw_url: str, *, allow_demo_local: bool = False) -> str:
    """Normalize URL and enforce scheme, length, no credentials, and safe ports."""
    url = raw_url.strip()
    if not url or len(url) > 2048:
        raise UnsafeUrlError("URL must be between 1 and 2,048 characters.")

    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UnsafeUrlError("Only http and https URLs are permitted.")
    if parsed.username or parsed.password:
        raise UnsafeUrlError("URLs containing embedded credentials are forbidden.")
    if not parsed.hostname:
        raise UnsafeUrlError("URL must include a valid hostname.")

    port = parsed.port
    if port is not None and port not in ALLOWED_PORTS:
        raise UnsafeUrlError(f"Port {port} is not permitted; only ports 80 and 443 are allowed.")

    host = parsed.hostname.lower().rstrip(".")
    if host in {"localhost", "localhost.localdomain"} or (
        host.endswith(".local") and not (allow_demo_local and host == "demo.verilens.local")
    ):
        raise UnsafeUrlError("Local hostnames are forbidden.")

    return urlunparse(
        (
            scheme,
            parsed.netloc,
            parsed.path or "/",
            parsed.params,
            parsed.query,
            "",
        )
    )


def resolve_and_validate_public_host(url: str) -> list[str]:
    """Resolve hostname via DNS and verify every address is globally routable."""
    parsed = urlparse(url)
    hostname = parsed.hostname
    if not hostname:
        raise UnsafeUrlError("URL is missing a hostname.")

    # Reject literal IP addresses that are non-public (including decimal/hex forms if parsed)
    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if _is_forbidden_ip(literal_ip):
            raise UnsafeUrlError(f"Target IP address {literal_ip} is not publicly routable.")
        return [str(literal_ip)]

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise UnsafeUrlError(f"Could not resolve hostname '{hostname}'.") from exc

    resolved_ips: list[str] = []
    for info in infos:
        addr = str(info[4][0])
        # Strip IPv6 zone index if present
        addr_clean = addr.split("%", 1)[0]
        ip_obj = ipaddress.ip_address(addr_clean)
        if _is_forbidden_ip(ip_obj):
            raise UnsafeUrlError(
                f"Hostname '{hostname}' resolved to restricted address {ip_obj}."
            )
        if addr_clean not in resolved_ips:
            resolved_ips.append(addr_clean)

    if not resolved_ips:
        raise UnsafeUrlError(f"No public IP addresses found for '{hostname}'.")
    return resolved_ips


def assert_safe_public_url(raw_url: str, *, allow_demo_local: bool = False) -> str:
    """Validate URL syntax and public DNS resolution (with explicit opt-in for demo host)."""
    normalized = normalize_and_validate_url(raw_url, allow_demo_local=allow_demo_local)
    parsed = urlparse(normalized)
    if allow_demo_local and parsed.hostname == "demo.verilens.local":
        return normalized
    resolve_and_validate_public_host(normalized)
    return normalized


async def safe_fetch_public_url(
    raw_url: str,
    *,
    timeout_seconds: float = 15.0,
    max_bytes: int = MAX_HTML_BYTES,
    pdf_max_bytes: int = MAX_PDF_BYTES,
    client: httpx.AsyncClient | None = None,
) -> SafeFetchResult:
    """Fetch a public URL with hop-by-hop redirect validation and size limits."""
    current_url = assert_safe_public_url(raw_url)
    owns_client = client is None
    http_client = client or httpx.AsyncClient(
        follow_redirects=False,
        timeout=httpx.Timeout(timeout_seconds),
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 VeriLensAI/0.1"
            ),
            "Accept": (
                "text/html,application/xhtml+xml,application/xml;q=0.9,"
                "text/plain;q=0.8,*/*;q=0.5"
            ),
            "Accept-Language": "en-US,en;q=0.9",
            "Upgrade-Insecure-Requests": "1",
        },
    )

    try:
        for _hop in range(MAX_REDIRECTS + 1):
            # Re-validate target URL and DNS resolution right before each request hop
            current_url = assert_safe_public_url(current_url)
            async with http_client.stream("GET", current_url) as resp:
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("Location")
                    if not location:
                        raise FetchLimitError("Redirect response missing Location header.")
                    current_url = urljoin(current_url, location)
                    continue

                raw_ct = resp.headers.get("Content-Type", "text/html")
                media_type = raw_ct.split(";", 1)[0].strip().lower()
                if media_type and media_type not in ALLOWED_CONTENT_TYPES:
                    raise FetchLimitError(
                        f"Unsupported content type '{media_type}'; expected HTML or plain text."
                    )

                active_max_bytes = pdf_max_bytes if media_type == "application/pdf" else max_bytes
                chunks: list[bytes] = []
                total = 0
                truncated = False
                async for chunk in resp.aiter_bytes():
                    remaining = active_max_bytes - total
                    if remaining <= 0:
                        truncated = True
                        break
                    if len(chunk) > remaining:
                        chunks.append(chunk[:remaining])
                        total += remaining
                        truncated = True
                        break
                    chunks.append(chunk)
                    total += len(chunk)

                raw_body = b"".join(chunks)
                resolved_ct = media_type or "text/html"
                if resolved_ct == "application/pdf":
                    return SafeFetchResult(
                        requested_url=raw_url,
                        final_url=current_url,
                        status_code=resp.status_code,
                        content_type=resolved_ct,
                        text="",
                        truncated=truncated,
                        raw_bytes=raw_body,
                    )
                encoding = resp.encoding or "utf-8"
                decoded = raw_body.decode(encoding, errors="replace")
                return SafeFetchResult(
                    requested_url=raw_url,
                    final_url=current_url,
                    status_code=resp.status_code,
                    content_type=resolved_ct,
                    text=decoded,
                    truncated=truncated,
                )

        raise FetchLimitError(f"Exceeded maximum of {MAX_REDIRECTS} HTTP redirects.")
    finally:
        if owns_client:
            await http_client.aclose()
