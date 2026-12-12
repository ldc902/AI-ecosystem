from __future__ import annotations

import asyncio
import ipaddress
import socket
from pathlib import Path

LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = 3128
MAX_HEADER_BYTES = 8_192
MAX_CONNECTIONS = 24
CONNECT_TIMEOUT_SECONDS = 8
IDLE_TIMEOUT_SECONDS = 45
CONNECTIONS = asyncio.Semaphore(MAX_CONNECTIONS)


def parse_connect_authority(value: object) -> tuple[str, int]:
    """Parse and restrict an HTTP CONNECT authority to a public HTTPS host."""
    if not isinstance(value, str) or not value or len(value) > 300:
        raise ValueError("A valid CONNECT authority is required.")
    authority = value.strip()
    if authority.startswith("["):
        closing = authority.find("]")
        if closing < 0 or authority[closing + 1:] != ":443":
            raise ValueError("Only HTTPS CONNECT on port 443 is allowed.")
        host = authority[1:closing]
    else:
        host, separator, port = authority.rpartition(":")
        if not separator or port != "443" or ":" in host:
            raise ValueError("Only HTTPS CONNECT on port 443 is allowed.")
    host = host.rstrip(".").lower()
    if (
        not host or host == "localhost"
        or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid"))
        or "%" in host or "@" in host or "/" in host or "\\" in host
    ):
        raise ValueError("Local and special-use hostnames are not allowed.")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("The CONNECT hostname is invalid.") from exc
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if len(host) > 253 or any(not label or len(label) > 63 for label in host.split(".")):
            raise ValueError("The CONNECT hostname is invalid.")
    else:
        if not address.is_global:
            raise ValueError("Private and reserved IP addresses are not allowed.")
    return host, 443


async def resolve_public_addresses(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """Resolve once, reject mixed/private DNS answers, and return pinned public IPs."""
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        try:
            records = await asyncio.wait_for(
                asyncio.to_thread(socket.getaddrinfo, host, 443, 0, socket.SOCK_STREAM),
                timeout=3,
            )
        except (OSError, asyncio.TimeoutError) as exc:
            raise ValueError("The CONNECT hostname could not be resolved safely.") from exc
        addresses = {
            ipaddress.ip_address(record[4][0].split("%", 1)[0])
            for record in records
            if record and len(record) > 4 and record[4]
        }
    else:
        addresses = {literal}
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("The CONNECT hostname resolves to a private or non-public address.")
    return sorted(addresses, key=lambda item: (item.version, item.compressed))


async def _write_error(writer: asyncio.StreamWriter, status: str, message: str) -> None:
    body = message.encode("utf-8", errors="replace")[:500]
    writer.write(
        f"HTTP/1.1 {status}\r\nConnection: close\r\nContent-Type: text/plain\r\n"
        f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body
    )
    try:
        await writer.drain()
    except OSError:
        pass


async def _pipe(source: asyncio.StreamReader, destination: asyncio.StreamWriter) -> None:
    while True:
        data = await asyncio.wait_for(source.read(64 * 1024), timeout=IDLE_TIMEOUT_SECONDS)
        if not data:
            return
        destination.write(data)
        await destination.drain()


async def _connect_pinned(
    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address],
) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    last_error: Exception | None = None
    for address in addresses:
        try:
            return await asyncio.wait_for(
                asyncio.open_connection(
                    host=address.compressed,
                    port=443,
                    family=socket.AF_INET6 if address.version == 6 else socket.AF_INET,
                ),
                timeout=CONNECT_TIMEOUT_SECONDS,
            )
        except (OSError, asyncio.TimeoutError) as exc:
            last_error = exc
    raise OSError("No validated public address accepted the HTTPS connection.") from last_error


async def handle_client(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    upstream_writer: asyncio.StreamWriter | None = None
    try:
        async with CONNECTIONS:
            try:
                header = await asyncio.wait_for(
                    reader.readuntil(b"\r\n\r\n"),
                    timeout=5,
                )
            except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
                await _write_error(writer, "400 Bad Request", "Invalid CONNECT request.")
                return
            if len(header) > MAX_HEADER_BYTES:
                await _write_error(writer, "431 Request Header Fields Too Large", "CONNECT headers are too large.")
                return
            try:
                first_line = header.split(b"\r\n", 1)[0].decode("ascii")
                method, authority, version = first_line.split(" ")
                if method != "CONNECT" or version not in {"HTTP/1.0", "HTTP/1.1"}:
                    raise ValueError("Only HTTPS CONNECT requests are supported.")
                host, port = parse_connect_authority(authority)
                addresses = await resolve_public_addresses(host)
            except (UnicodeDecodeError, ValueError) as exc:
                await _write_error(writer, "403 Forbidden", str(exc))
                return
            try:
                upstream_reader, upstream_writer = await _connect_pinned(addresses)
            except OSError as exc:
                await _write_error(writer, "502 Bad Gateway", str(exc))
                return
            writer.write(
                b"HTTP/1.1 200 Connection Established\r\n"
                b"Proxy-Agent: AI-Ecosystem-Public-Egress\r\n\r\n"
            )
            await writer.drain()
            await asyncio.gather(
                _pipe(reader, upstream_writer),
                _pipe(upstream_reader, writer),
            )
    except (asyncio.TimeoutError, OSError, ConnectionError):
        pass
    finally:
        if upstream_writer is not None:
            upstream_writer.close()
            try:
                await upstream_writer.wait_closed()
            except OSError:
                pass
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


async def main() -> None:
    heartbeat = Path("/tmp/proxy.heartbeat")
    server = await asyncio.start_server(
        handle_client,
        LISTEN_HOST,
        LISTEN_PORT,
        limit=MAX_HEADER_BYTES + 1,
    )
    async with server:
        while True:
            heartbeat.touch()
            await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(main())
