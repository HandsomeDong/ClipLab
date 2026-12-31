"""HTTPS transport for the web worker. Platform/domain checks run in media_web.client_for."""
from __future__ import annotations

import ipaddress
import socket
import time
from collections.abc import Callable

import httpx

from cliplab_backend.services.media_web import MediaError


class CheckedBody(httpx.SyncByteStream):
    def __init__(self, stream: httpx.SyncByteStream, check: Callable[[], None]):
        self.stream, self.check = stream, check

    def __iter__(self):
        for chunk in self.stream:
            self.check()
            yield chunk

    def close(self):
        self.stream.close()


class PublicTransport(httpx.HTTPTransport):
    def __init__(self, check: Callable[[], None]):
        # Connections pinned to one IP must not be pooled across virtual hosts.
        super().__init__(trust_env=False, limits=httpx.Limits(max_keepalive_connections=0))
        self.check = check

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if request.url.scheme != "https" or request.url.port is not None or request.url.userinfo:
            raise MediaError("仅允许平台 HTTPS 地址。")
        for attempt in range(3):
            self.check()
            try:
                addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
                public = []
                for info in addresses:
                    ip = ipaddress.ip_address(info[4][0])
                    if not ip.is_global or ip.is_multicast or ip.is_reserved:
                        raise MediaError("平台解析到了非公网地址，已停止请求。")
                    public.append(str(ip))
                if not public:
                    raise socket.gaierror()
                # Connect to the validated IP, preserving the original Host and TLS name.
                pinned = httpx.Request(request.method, request.url.copy_with(host=public[attempt % len(public)]),
                                       headers=request.headers, stream=request.stream,
                                       extensions={**request.extensions, "sni_hostname": host})
                response = super().handle_request(pinned)
                response.stream = CheckedBody(response.stream, self.check)
                return response
            except (httpx.ConnectError, httpx.ConnectTimeout, socket.gaierror):
                if attempt == 2:
                    raise MediaError("无法连接平台，请检查 NAS 的 DNS 和外网连接。") from None
                time.sleep(1 + attempt)
        raise AssertionError("unreachable")
