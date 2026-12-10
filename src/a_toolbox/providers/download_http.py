"""Bounded HTTPS requests to the selected site's page and media servers."""

import http.client
import ipaddress
import socket
import ssl
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    HTTPSHandler,
    Request,
    build_opener,
)

from ..contracts import ToolError

METADATA_HOSTS = {"www.youtube.com", "youtubei.googleapis.com", "i.ytimg.com"}
_PAGE_HOSTS = {
    "youtube": METADATA_HOSTS,
    "facebook": {"www.facebook.com", "m.facebook.com"},
    "pinterest": {"www.pinterest.com"},
    "bilibili": {"www.bilibili.com", "api.bilibili.com"},
}
_MEDIA_SUFFIXES = {
    "youtube": (".googlevideo.com",),
    "facebook": (".fbcdn.net",),
    "pinterest": (),
    "bilibili": (".bilivideo.com", ".bilivideo.cn"),
}
_MEDIA_HOSTS = {
    "pinterest": {"v1.pinimg.com", "v.pinimg.com"},
    "bilibili": {"upos-hz-mirrorakam.akamaized.net"},
}
METADATA_BYTES = 8 * 1024 * 1024
REDIRECTS = {301, 302, 303, 307, 308}


def _blocked():
    return ToolError(
        "unsupported_url", "The video requested an unsupported network destination."
    )


def allowed_host(url, *, media, site="youtube"):
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if (
            parts.scheme != "https"
            or parts.username is not None
            or parts.password is not None
            or parts.port not in (None, 443)
            or not url.isascii()
            or "\\" in url
            or any(ord(c) <= 32 or ord(c) == 127 for c in url)
        ):
            raise _blocked()
    except ValueError as exc:
        raise _blocked() from exc
    if not media and host in _PAGE_HOSTS.get(site, ()):
        return host
    # YouTube's extractor also probes its delivery CDN during extraction.
    if (media or site == "youtube") and (
        host in _MEDIA_HOSTS.get(site, ())
        or (
            host.endswith(_MEDIA_SUFFIXES.get(site, ()))
            and all(
                label and len(label) <= 63 and label.replace("-", "").isalnum()
                for label in host.split(".")
            )
        )
    ):
        return host
    raise _blocked()


def _public_addresses(host, port):
    resolved = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for _, _, _, _, address in resolved:
        ip = ipaddress.ip_address(address[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise _blocked()
    if not resolved:
        raise OSError("The video host could not be resolved.")
    return sorted(resolved, key=lambda row: row[0] != socket.AF_INET)


class _PublicTLS(http.client.HTTPSConnection):
    def connect(self):
        # Keep the DNS name for TLS verification. Connect only to addresses from
        # this lookup, even when the operator uses an HTTP CONNECT proxy.
        host = self._tunnel_host or self.host
        self._addresses = _public_addresses(host, self._tunnel_port or self.port)
        if not self._tunnel_host:
            self._create_connection = self._connect_direct
        super().connect()

    def _connect_direct(self, address, timeout, source_address):
        for family, kind, proto, _, peer in self._addresses:
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(timeout)
                if source_address:
                    sock.bind(source_address)
                sock.connect(peer)
                return sock
            except OSError as exc:
                sock.close()
                last_error = exc
        raise last_error

    def _tunnel(self):
        original = self._tunnel_host
        original_headers = self._tunnel_headers
        peer = self._addresses[0][4][0]
        self._tunnel_host = f"[{peer}]" if ":" in peer else peer
        self._tunnel_headers = {
            key: value
            for key, value in original_headers.items()
            if key.lower() != "host"
        }
        self._tunnel_headers["Host"] = f"{self._tunnel_host}:{self._tunnel_port}"
        try:
            super()._tunnel()
        finally:
            self._tunnel_host = original
            self._tunnel_headers = original_headers


class _HTTPS(HTTPSHandler):
    def https_open(self, request):
        return self.do_open(_PublicTLS, request, context=self._context)


class _ManualRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _too_large():
    return ToolError("size_limit", "The video download exceeds its byte limit.")


class _Body:
    def __init__(self, response, budget, limit, method, *, media):
        self._response = response
        self._budget = budget
        self._remaining = limit
        self.headers = response.headers
        self.status = response.status
        self.reason = response.reason
        self.url = response.geturl()
        value = self.headers.get("Content-Length")
        self._expected = None
        if method != "HEAD" and value is not None:
            if not value.isascii() or not value.isdecimal() or len(value) > 20:
                raise ToolError(
                    "invalid_output", "The video server returned an invalid length."
                )
            self._expected = int(value)
            if self._expected > min(limit, budget.remaining_bytes):
                raise _too_large()
        encoding = self.headers.get("Content-Encoding", "identity").lower()
        if encoding != "identity" and (media or encoding != "gzip"):
            raise ToolError(
                "invalid_output",
                "The video server returned an unsupported content encoding.",
            )

    def read(self, size=-1):
        if size == 0:
            return b""
        available = min(self._remaining, self._budget.remaining_bytes)
        take = available + 1 if size is None or size < 0 else min(size, available + 1)
        try:
            data = self._response.read(take)
        except http.client.IncompleteRead as exc:
            raise ToolError(
                "download_incomplete", "The video transfer ended early.", retryable=True
            ) from exc
        self._budget.charge(len(data))
        self._remaining -= len(data)
        if self._remaining < 0:
            raise _too_large()
        if self._expected is not None:
            self._expected -= len(data)
            if self._expected < 0 or (not data and self._expected):
                raise ToolError(
                    "download_incomplete",
                    "The video transfer length changed.",
                    retryable=True,
                )
            if (size is None or size < 0) and self._expected:
                raise ToolError(
                    "download_incomplete",
                    "The video transfer ended early.",
                    retryable=True,
                )
        return data

    @property
    def closed(self):
        return self._response.closed

    def readable(self):
        return True

    def close(self):
        self._response.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class DownloadHTTP:
    def __init__(self, max_bytes, *, cookiejar=None, site="youtube"):
        self.site = site
        self.remaining_bytes = max_bytes
        self.cookiejar = CookieJar() if cookiejar is None else cookiejar
        self._opener = build_opener(
            _HTTPS(context=ssl.create_default_context()),
            _ManualRedirect(),
            HTTPCookieProcessor(self.cookiejar),
        )
        self._requests = 0

    def charge(self, size):
        self.remaining_bytes -= size
        if self.remaining_bytes < 0:
            raise _too_large()

    def open(
        self,
        url,
        *,
        headers=None,
        data=None,
        method=None,
        max_response_bytes=None,
        media=False,
    ):
        method = method or ("POST" if data is not None else "GET")
        if method not in ("GET", "HEAD", "POST") or (
            data is not None and not isinstance(data, bytes)
        ):
            raise ToolError(
                "unsupported_url", "The video requested an unsupported HTTP operation."
            )
        headers = {
            k: v
            for k, v in (headers or {}).items()
            if k.lower()
            not in {
                "host",
                "connection",
                "accept-encoding",
                "content-length",
                "transfer-encoding",
            }
            and not k.lower().startswith(("proxy-", "ytdl-"))
        }
        headers["Accept-Encoding"] = "identity"
        host = allowed_host(url, media=media, site=self.site)
        for hop in range(6):
            self._requests += 1
            if self._requests > 128:
                raise ToolError("size_limit", "The video exceeded the request limit.")
            self.charge(len(data or b""))
            request = Request(url, data=data, headers=headers, method=method)
            error = None
            try:
                response = self._opener.open(request, timeout=15)
            except HTTPError as exc:
                if exc.code in REDIRECTS:
                    with exc:
                        location = exc.headers.get("Location")
                    if not location or hop == 5:
                        raise ToolError(
                            "download_failed",
                            "The video redirect could not be followed.",
                        )
                    url = urljoin(url, location)
                    next_host = allowed_host(url, media=media, site=self.site)
                    if exc.code == 303 or (exc.code in (301, 302) and method == "POST"):
                        method, data = "GET", None
                    if host != next_host:
                        if data is not None:
                            raise _blocked()
                        headers = {
                            k: v
                            for k, v in headers.items()
                            if k.lower()
                            not in {"authorization", "cookie", "origin", "referer"}
                        }
                    host = next_host
                    continue
                response = error = exc
            limit = self.remaining_bytes if media else METADATA_BYTES
            if max_response_bytes is not None:
                limit = min(limit, max_response_bytes)
            try:
                body = _Body(response, self, limit, method, media=media)
            except BaseException:
                response.close()
                raise
            if error is not None:
                raise HTTPError(url, error.code, error.reason, error.headers, body)
            return body
