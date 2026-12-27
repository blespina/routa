"""WebSocket connection handler and server entry points for ``routa serve``."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from functools import partial
from typing import Any, AsyncIterator, Callable, Optional

from routa.server.router import EnvelopeRouter
from routa.server.session import Session
from routa.solvers.base import BaseSolver

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
DEFAULT_MAX_SIZE = 1_048_576


async def handle_connection(
    websocket: Any,
    *,
    solver_factory: Optional[Callable[[], BaseSolver]] = None,
    max_queue_size: int = 256,
) -> None:
    """Serve one WebSocket connection with a fresh stateless session.

    Parameters
    ----------
    websocket : Any
        Connected WebSocket protocol object from ``websockets``.
    solver_factory : Callable[[], BaseSolver] | None, optional
        Optional solver factory override; defaults to the fixed pipeline.
    max_queue_size : int, optional
        Maximum queued outbound envelopes, by default ``256``.
    """
    from websockets.exceptions import ConnectionClosed

    session = Session(
        max_queue_size=max_queue_size,
        solver_factory=solver_factory,
    )
    router = EnvelopeRouter(session)
    sender = asyncio.create_task(session.send_loop(websocket))
    try:
        async for raw_message in websocket:
            outcome = await router.handle_text(raw_message)
            if outcome.close_code is not None:
                if not sender.done():
                    await session.out_queue.join()
                await websocket.close(
                    code=outcome.close_code,
                    reason="policy violation",
                )
                break
    except ConnectionClosed:
        pass
    finally:
        session.request_cancel()
        if not sender.done():
            sender.cancel()
        with suppress(asyncio.CancelledError, ConnectionClosed):
            await sender


@asynccontextmanager
async def serving(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    max_size: int = DEFAULT_MAX_SIZE,
    *,
    solver_factory: Optional[Callable[[], BaseSolver]] = None,
    max_queue_size: int = 256,
) -> AsyncIterator[Any]:
    """Run a WebSocket server context bound to the requested address.

    Parameters
    ----------
    host : str, optional
        Bind host, by default ``"127.0.0.1"``.
    port : int, optional
        Bind port; use ``0`` for an ephemeral port, by default ``8765``.
    max_size : int, optional
        Maximum incoming message size in bytes, by default ``1048576``.
    solver_factory : Callable[[], BaseSolver] | None, optional
        Optional solver factory override for tests or embedding.
    max_queue_size : int, optional
        Maximum queued outbound envelopes per connection.

    Yields
    ------
    Any
        Running ``websockets`` server object.
    """
    from websockets.asyncio.server import serve

    handler = partial(
        handle_connection,
        solver_factory=solver_factory,
        max_queue_size=max_queue_size,
    )
    async with serve(
        handler,
        host,
        port,
        max_size=max_size,
    ) as server:
        yield server


async def serve_forever(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    max_size: int = DEFAULT_MAX_SIZE,
    *,
    solver_factory: Optional[Callable[[], BaseSolver]] = None,
    max_queue_size: int = 256,
) -> None:
    """Serve connections until cancelled or interrupted.

    Parameters
    ----------
    host : str, optional
        Bind host, by default ``"127.0.0.1"``.
    port : int, optional
        Bind port, by default ``8765``.
    max_size : int, optional
        Maximum incoming message size in bytes, by default ``1048576``.
    solver_factory : Callable[[], BaseSolver] | None, optional
        Optional solver factory override.
    max_queue_size : int, optional
        Maximum queued outbound envelopes per connection.
    """
    async with serving(
        host=host,
        port=port,
        max_size=max_size,
        solver_factory=solver_factory,
        max_queue_size=max_queue_size,
    ) as server:
        await server.serve_forever()


__all__ = [
    "DEFAULT_HOST",
    "DEFAULT_MAX_SIZE",
    "DEFAULT_PORT",
    "handle_connection",
    "serve_forever",
    "serving",
]
