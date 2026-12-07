import socket
from email.message import Message
from io import BytesIO
from urllib.error import HTTPError
from urllib.response import addinfourl

import pytest

from a_toolbox.contracts import ToolError
from a_toolbox.providers import download_http as network

WATCH = "https://www.youtube.com/watch?v=YE7VzlLtp-4"
MEDIA = "https://media.googlevideo.com/videoplayback"


def response(url=WATCH, body=b"video", status=200, **headers):
    message = Message()
    for key, value in headers.items():
        message[key] = value
    result = addinfourl(BytesIO(body), message, url, status)
    result.reason = "test response"
    return result


def redirect(url, target):
    original = response(url, status=302, Location=target)
    return HTTPError(url, 302, "Redirect", original.headers, original)


@pytest.mark.parametrize(
    "url",
    [
        "http://www.youtube.com/watch",
        "https://example.com/movie",
        "https://video.googlevideo.com:8443/a",
        "https://guest@www.youtube.com/",
    ],
)
def test_only_approved_https_endpoints_are_opened(url, monkeypatch):
    transport = network.DownloadHTTP(1024)
    monkeypatch.setattr(
        transport._opener, "open", lambda *a, **kw: pytest.fail("opened")
    )
    with pytest.raises(ToolError, match="unsupported network destination"):
        transport.open(url)


def test_media_redirects_stay_on_the_cdn_and_strip_origin_headers(monkeypatch):
    transport = network.DownloadHTTP(60)
    requests = []

    def serve(request, **kwargs):
        requests.append(request)
        if len(requests) == 1:
            raise redirect(request.full_url, "https://video.googlevideo.com/movie")
        return response(request.full_url)

    monkeypatch.setattr(transport._opener, "open", serve)
    with transport.open(
        MEDIA, media=True, headers={"Cookie": "v=test", "Range": "bytes=0-4"}
    ) as stream:
        assert stream.read() == b"video"
    assert requests[1].get_header("Range") == "bytes=0-4"
    assert requests[1].get_header("Cookie") is None
    monkeypatch.setattr(
        transport._opener,
        "open",
        lambda req, **kw: (_ for _ in ()).throw(redirect(req.full_url, WATCH)),
    )
    with pytest.raises(ToolError, match="unsupported network destination"):
        transport.open(MEDIA, media=True)


def test_byte_budget_spans_metadata_and_unknown_length_media(monkeypatch):
    transport = network.DownloadHTTP(10)
    monkeypatch.setattr(
        transport._opener, "open", lambda req, **kw: response(req.full_url)
    )
    with transport.open(WATCH, data=b"post") as meta:
        assert meta.read() == b"video"
    assert transport.remaining_bytes == 1
    with (
        transport.open(MEDIA, media=True) as media,
        pytest.raises(ToolError, match="byte limit"),
    ):
        media.read(8192)


def test_announced_size_truncation_and_http_error_body_have_limits(monkeypatch):
    transport = network.DownloadHTTP(64)
    monkeypatch.setattr(
        transport._opener,
        "open",
        lambda req, **kw: response(**{"Content-Length": "100"}),
    )
    with pytest.raises(ToolError, match="byte limit"):
        transport.open(MEDIA, media=True)
    monkeypatch.setattr(
        transport._opener,
        "open",
        lambda req, **kw: response(**{"Content-Length": "12"}),
    )
    with (
        transport.open(MEDIA, media=True) as stream,
        pytest.raises(ToolError, match="ended early"),
    ):
        stream.read()

    def deny(req, **kwargs):
        denied = response(status=403)
        raise HTTPError(req.full_url, 403, "Denied", denied.headers, denied)

    monkeypatch.setattr(transport._opener, "open", deny)
    with pytest.raises(HTTPError) as caught:
        transport.open(WATCH, max_response_bytes=2)
    with caught.value as denied, pytest.raises(ToolError, match="byte limit"):
        denied.read()


def test_entire_dns_answer_must_be_public(monkeypatch):
    def resolve(*args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
            for ip in ("8.8.8.8", "127.0.0.1")
        ]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(ToolError, match="unsupported network destination"):
        network._public_addresses("www.youtube.com", 443)


def test_proxy_connect_matches_validated_peer_and_tls_keeps_name(monkeypatch):
    connection = network._PublicTLS("proxy.example", 8080)
    connection.set_tunnel("www.youtube.com", 443)
    connection._addresses = [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
    ]

    def check_authority(conn):
        assert conn._tunnel_host == "8.8.8.8"
        assert conn._tunnel_headers["Host"] == "8.8.8.8:443"

    monkeypatch.setattr(network.http.client.HTTPConnection, "_tunnel", check_authority)
    connection._tunnel()
    assert connection._tunnel_host == "www.youtube.com"
