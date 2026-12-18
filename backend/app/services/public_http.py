"""Transport for outbound HTTP to public feed and article destinations."""
import asyncio
import ipaddress
import socket

import httpx


class PublicHTTPTransport(httpx.AsyncHTTPTransport):
    def __init__(self):
        # Pool keys on the wire use the vetted IP, so never reuse connections across hostnames.
        super().__init__(trust_env=False, limits=httpx.Limits(max_connections=20, max_keepalive_connections=0))

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        origin = request.url
        if origin.scheme not in {"http", "https"} or not origin.host or origin.userinfo:
            raise httpx.ConnectError("Invalid public HTTP destination", request=request)
        hostname = origin.raw_host.decode("ascii")
        try:
            infos = await asyncio.wait_for(
                asyncio.get_running_loop().getaddrinfo(hostname, None, type=socket.SOCK_STREAM), timeout=5
            )
        except (OSError, asyncio.TimeoutError) as exc:
            raise httpx.ConnectError("Could not resolve public HTTP destination", request=request) from exc
        allowed = []
        for info in infos:
            addr = ipaddress.ip_address(info[4][0])
            if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
                addr = addr.ipv4_mapped
            if not addr.is_global or addr.is_multicast or addr.is_reserved or getattr(addr, "scope_id", None):
                raise httpx.ConnectError("Refusing to fetch a non-public address", request=request)
            if str(addr) not in allowed:
                allowed.append(str(addr))
        if not allowed:
            raise httpx.ConnectError("No public address found", request=request)

        # httpcore connects to the numeric URL, but uses sni_hostname to verify the
        # certificate for the original domain. Keep HTTP Host set to that domain too.
        for address in allowed[:2]:
            wire = httpx.Request(
                request.method, origin.copy_with(host=address),
                headers=request.headers, stream=request.stream,
                extensions={**request.extensions, "sni_hostname": hostname},
            )
            try:
                return await super().handle_async_request(wire)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                last_connect_error = exc
        raise last_connect_error


def public_client(**kwargs) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=PublicHTTPTransport(), trust_env=False, max_redirects=6, **kwargs)
