from contextlib import contextmanager
import ipaddress
import logging
import socket
import threading
import time
from typing import List, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
import requests

DEFAULT_TIMEOUT_SECONDS = 10
DEFAULT_CONNECT_TIMEOUT_SECONDS = 5
DEFAULT_TOTAL_READ_TIMEOUT_SECONDS = 20
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB hard cap to avoid container OOM
MAX_REDIRECTS = 5
_BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata",
    "metadata.google.internal",
    "metadata.goog",
}
_BLOCKED_SUFFIXES = (".internal", ".local", ".localhost")
_ALLOWED_CONTENT_HINTS = ("text/", "html", "xml", "xhtml")

_PINNED_TLS = threading.local()
_HOOK_LOCK = threading.Lock()
_HOOK_INSTALLED = False


def _is_public_global_ip(ip_obj: ipaddress._BaseAddress) -> bool:
    """Returns True strictly for routable public unicast IPs (blocks multicast, private, link-local, etc.)."""
    if isinstance(ip_obj, ipaddress.IPv6Address):
        if ip_obj.ipv4_mapped is not None:
            return _is_public_global_ip(ip_obj.ipv4_mapped)
        if ip_obj.sixtofour is not None and not _is_public_global_ip(ip_obj.sixtofour):
            return False
        if ip_obj.teredo is not None:
            server_ip, client_ip = ip_obj.teredo
            if not _is_public_global_ip(server_ip) or not _is_public_global_ip(client_ip):
                return False
    return (
        bool(ip_obj.is_global)
        and not ip_obj.is_multicast
        and not ip_obj.is_private
        and not ip_obj.is_loopback
        and not ip_obj.is_link_local
        and not ip_obj.is_reserved
        and not ip_obj.is_unspecified
    )


def validate_public_http_url(url: str) -> List[str]:
    """Validates http(s) URL and returns verified public/global IP strings (SSRF guard)."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme!r}")
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("URL missing hostname.")
    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(_BLOCKED_SUFFIXES):
        raise ValueError(f"Blocked internal hostname: {hostname}")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError as e:
        raise ValueError(f"DNS resolution failed for {hostname}: {e}") from e

    if not addr_infos:
        raise ValueError(f"No IP addresses resolved for {hostname}")

    validated_ips: List[str] = []
    for info in addr_infos:
        ip_str = info[4][0]
        ip_obj = ipaddress.ip_address(ip_str)
        if not _is_public_global_ip(ip_obj):
            raise ValueError(f"Blocked non-public IP {ip_obj} for host {hostname}")
        if ip_str not in validated_ips:
            validated_ips.append(ip_str)
    return validated_ips


def _ensure_dns_pin_hook() -> None:
    """Installs a thread-local DNS pinning hook on urllib3 to prevent DNS rebinding (TOCTOU)."""
    global _HOOK_INSTALLED
    if _HOOK_INSTALLED:
        return
    with _HOOK_LOCK:
        if _HOOK_INSTALLED:
            return
        try:
            from urllib3.util import connection as urllib3_connection
        except Exception:
            _HOOK_INSTALLED = True
            return

        orig_create_connection = urllib3_connection.create_connection

        def _pinned_create_connection(address, *args, **kwargs):
            host, port = address
            pinned_map = getattr(_PINNED_TLS, "pinned_hosts", None)
            if pinned_map:
                norm_host = (host or "").strip().lower().rstrip(".")
                pinned_ip = pinned_map.get((norm_host, int(port)))
                if pinned_ip:
                    return orig_create_connection((pinned_ip, port), *args, **kwargs)
            return orig_create_connection(address, *args, **kwargs)

        urllib3_connection.create_connection = _pinned_create_connection
        _HOOK_INSTALLED = True


@contextmanager
def _pin_host_ip(url: str, ip_addr: str):
    _ensure_dns_pin_hook()
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    prev = getattr(_PINNED_TLS, "pinned_hosts", None)
    new_map = dict(prev) if prev else {}
    new_map[(host, int(port))] = ip_addr
    _PINNED_TLS.pinned_hosts = new_map
    try:
        yield
    finally:
        if prev is None:
            if hasattr(_PINNED_TLS, "pinned_hosts"):
                delattr(_PINNED_TLS, "pinned_hosts")
        else:
            _PINNED_TLS.pinned_hosts = prev


def _extract_readable_text(html_bytes: bytes, encoding: str) -> str:
    html_text = html_bytes.decode(encoding or "utf-8", errors="replace")
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    raw_text = soup.get_text(separator="\n")
    lines = (line.strip() for line in raw_text.splitlines())
    chunks = (phrase.strip() for line in lines for phrase in line.split("  "))
    return "\n".join(chunk for chunk in chunks if chunk)


def extract_content_with_metadata(
    url: str,
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    total_timeout: int = DEFAULT_TOTAL_READ_TIMEOUT_SECONDS,
    max_bytes: int = MAX_RESPONSE_BYTES,
    max_redirects: int = MAX_REDIRECTS,
) -> Tuple[str, str]:
    """Fetches URL with SSRF-checked DNS-pinned hop-by-hop redirects, byte cap, and total deadline.

    Returns (extracted_text, final_resolved_url). Even when the destination returns 403/404,
    final_resolved_url is returned so callers retain the canonical destination URL.
    """
    current_url = (url or "").strip()
    if not current_url:
        return "", ""

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/128.0.0.0 Safari/537.36"
        )
    }

    logging.info("Scraping: %s", current_url)
    deadline = time.monotonic() + max(timeout, total_timeout)

    with requests.Session() as session:
        session.trust_env = False  # Ignore ambient proxy env vars to prevent SSRF bypass
        for hop in range(max_redirects + 1):
            try:
                validated_ips = validate_public_http_url(current_url)
            except ValueError as e:
                logging.warning("Blocked unsafe URL %s: %s", current_url, e)
                return "", ""

            remaining_time = deadline - time.monotonic()
            if remaining_time <= 0:
                logging.warning("Total scrape deadline exceeded for %s", current_url)
                return "", current_url

            req_timeout = (min(DEFAULT_CONNECT_TIMEOUT_SECONDS, remaining_time), min(timeout, remaining_time))

            try:
                with _pin_host_ip(current_url, validated_ips[0]):
                    with session.get(
                        current_url,
                        headers=headers,
                        timeout=req_timeout,
                        allow_redirects=False,
                        stream=True,
                    ) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            location = response.headers.get("Location")
                            if not location:
                                logging.warning("Redirect without Location header from %s", current_url)
                                return "", current_url
                            if hop >= max_redirects:
                                logging.warning("Exceeded max redirects (%d) for %s", max_redirects, url)
                                return "", current_url
                            current_url = urljoin(current_url, location.strip())
                            continue

                        if response.status_code in {403, 404, 410, 429, 451}:
                            logging.warning(
                                "HTTP %d scraping %s (canonical URL preserved).",
                                response.status_code,
                                current_url,
                            )
                            return "", current_url

                        response.raise_for_status()

                        content_type = (response.headers.get("Content-Type") or "").lower()
                        if content_type and not any(hint in content_type for hint in _ALLOWED_CONTENT_HINTS):
                            logging.warning(
                                "Skipping non-text Content-Type %r for %s", content_type, current_url
                            )
                            return "", current_url

                        chunks = []
                        total = 0
                        for chunk in response.iter_content(chunk_size=16384):
                            if time.monotonic() > deadline:
                                logging.warning("Read deadline exceeded streaming %s", current_url)
                                break
                            if not chunk:
                                continue
                            remaining = max_bytes - total
                            if remaining <= 0:
                                break
                            if len(chunk) > remaining:
                                chunks.append(chunk[:remaining])
                                total += remaining
                                break
                            chunks.append(chunk)
                            total += len(chunk)

                        encoding = response.encoding or "utf-8"
                        text = _extract_readable_text(b"".join(chunks), encoding)
                        return text, current_url

            except requests.RequestException as e:
                logging.warning("Failed to scrape %s: %s", current_url, e)
                return "", current_url
            except Exception as e:
                logging.warning("Unexpected error scraping %s: %s", current_url, e)
                return "", current_url

    return "", current_url


def extract_content(url: str) -> str:
    """Backward-compatible wrapper returning extracted text only."""
    text, _ = extract_content_with_metadata(url)
    return text


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
