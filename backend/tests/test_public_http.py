import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest

from app.services.public_http import public_client


@pytest.mark.asyncio
@pytest.mark.parametrize("ip", ["8.8.8.8", "2606:4700:4700::1111"])
async def test_public_connection_keeps_vetted_ip_and_tls_identity(monkeypatch, ip):
    resolver = AsyncMock(return_value=[(0, 0, 0, "", (ip, 0))])
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolver)

    async def send(_, wire):
        assert wire.url.host == ip
        assert wire.headers["host"] == "news.example"
        assert wire.extensions["sni_hostname"] == "news.example"
        return httpx.Response(200, text="article")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    async with public_client() as client:
        response = await client.get("https://news.example/story")
    assert str(response.url) == "https://news.example/story"
    resolver.assert_awaited_once()


@pytest.mark.asyncio
async def test_redirect_requires_new_public_destination_validation(monkeypatch):
    resolver = AsyncMock(side_effect=[
        [(0, 0, 0, "", ("8.8.8.8", 0))],
        [(0, 0, 0, "", ("127.0.0.1", 0))],
    ])
    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolver)
    send = AsyncMock(return_value=httpx.Response(302, headers={"Location": "https://unapproved.example/story"}))
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    async with public_client(follow_redirects=True) as client:
        with pytest.raises(httpx.ConnectError, match="non-public"):
            await client.get("https://news.example/story")
    send.assert_awaited_once()
    assert resolver.await_count == 2
