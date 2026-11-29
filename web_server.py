import asyncio
import os


async def _handle_client(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
) -> None:
    try:
        # 요청 헤더를 끝까지 읽음
        while True:
            line = await reader.readline()
            if not line or line == b"\r\n":
                break

        body = b"OK - Bot is running"
        response = (
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: text/plain; charset=utf-8\r\n"
            + f"Content-Length: {len(body)}\r\n".encode("ascii")
            + b"Connection: close\r\n\r\n"
            + body
        )
        writer.write(response)
        await writer.drain()
    except Exception:
        pass
    finally:
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass


async def start_dummy_web_server() -> asyncio.base_events.Server:
    port = int(os.environ.get("PORT", "10000"))
    server = await asyncio.start_server(_handle_client, host="0.0.0.0", port=port)
    print(f"[WebServer] Dummy HTTP server listening on 0.0.0.0:{port}")
    return server
