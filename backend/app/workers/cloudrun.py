"""Run the ARQ worker on Cloud Run (or any platform that requires an HTTP port).

Cloud Run services must listen on ``$PORT``. This starts the worker plus a minimal health server:
``GET /healthz`` answers 200 while the worker loop is alive, 503 once it has stopped, so Cloud
Run's liveness probe restarts a dead worker. Deploy with min-instances >= 1 and CPU always
allocated (no request-driven CPU throttling). Locally, ``arq app.workers.main.WorkerSettings`` is
equivalent.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal

from arq.worker import create_worker

from app.core.logging import get_logger
from app.workers.main import WorkerSettings

log = get_logger(__name__)


async def _health(task: asyncio.Task[None], port: int) -> asyncio.Server:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(reader.readline(), timeout=5)
            ok = not task.done()
            status = "200 OK" if ok else "503 Service Unavailable"
            body = b"ok" if ok else b"worker stopped"
            writer.write(
                f"HTTP/1.1 {status}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\n"
                "Connection: close\r\n\r\n".encode()
                + body
            )
            await writer.drain()
        writer.close()

    return await asyncio.start_server(handle, "0.0.0.0", port)  # noqa: S104 - container port


async def main() -> None:
    worker = create_worker(WorkerSettings, handle_signals=False)  # type: ignore[arg-type]  # arq CLI passes the class too
    task = asyncio.create_task(worker.async_run())
    server = await _health(task, int(os.environ.get("PORT", "8080")))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    log.info("worker.cloudrun_started")
    waiter = asyncio.create_task(stop.wait())
    await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
    # SIGTERM: Cloud Run gives 10 s; close lets running jobs finish up to the worker's timeout
    server.close()
    await worker.close()
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


if __name__ == "__main__":
    asyncio.run(main())
