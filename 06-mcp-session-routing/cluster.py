"""Start two workers and the proxy, and play shoppers against them."""

import asyncio
import socket
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import uvicorn
from mcp import Client, MCPError
from proxy import Proxy

WORKER = Path(__file__).parent / "worker.py"
ITEMS = ["tea", "rice", "soap", "bread"]


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def wait_until_open(port: int) -> None:
    for _ in range(200):
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.close()
            return
        except OSError:
            await asyncio.sleep(0.1)
    raise TimeoutError(f"nothing is listening on port {port}")


@dataclass
class Cluster:
    url: str
    proxy: Proxy
    processes: dict[str, subprocess.Popen]

    def stop(self, name: str) -> None:
        self.processes[name].kill()
        self.processes[name].wait()


@asynccontextmanager
async def cluster(sticky: bool, stateless: bool):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        ports = {name: free_port() for name in ("A", "B")}
        flags = ["--stateless"] if stateless else []
        processes = {
            name: subprocess.Popen(
                [sys.executable, WORKER, str(port), name, str(Path(folder) / "shared.db"), *flags],
                stderr=subprocess.DEVNULL,
            )
            for name, port in ports.items()
        }
        try:
            for port in ports.values():
                await wait_until_open(port)
            proxy = Proxy({n: f"http://127.0.0.1:{p}" for n, p in ports.items()}, sticky)
            front = free_port()
            config = uvicorn.Config(
                proxy.app, port=front, log_level="critical", timeout_graceful_shutdown=1
            )
            web = uvicorn.Server(config)
            serving = asyncio.create_task(web.serve())
            try:
                await wait_until_open(front)
                yield Cluster(f"http://127.0.0.1:{front}/mcp", proxy, processes)
            finally:
                web.should_exit = True
                await serving
        finally:
            for process in processes.values():
                process.kill()
                process.wait()


@dataclass
class Score:
    calls: int = 0
    calls_ok: int = 0
    baskets: int = 0
    baskets_ok: int = 0
    sessions: int = 0  # session IDs the proxy saw
    workers: Counter = field(default_factory=Counter)
    errors: Counter = field(default_factory=Counter)


async def shopper(url: str, mode: str, handles: bool, score: Score, halfway=None) -> None:
    """Add four items. The basket is right if the last answer says four."""
    score.baskets += 1
    score.calls += len(ITEMS)
    last = 0
    try:
        async with Client(url, mode=mode, read_timeout_seconds=10) as client:
            basket = None
            if handles:
                basket = (await client.call_tool("create_basket", {})).structured_content["result"]
            for i, item in enumerate(ITEMS):
                if halfway and i == len(ITEMS) // 2:
                    await halfway()
                try:
                    if basket:
                        arguments = {"basket_id": basket, "item": item}
                        result = await client.call_tool("add_to_basket", arguments)
                    else:
                        result = await client.call_tool("add_item", {"item": item})
                except MCPError as error:
                    score.errors[f"{type(error).__name__}: {error}"] += 1
                    continue
                if result.is_error:
                    score.errors[f"tool error: {result.content[0].text}"] += 1
                    continue
                score.calls_ok += 1
                score.workers[result.structured_content["worker"]] += 1
                last = result.structured_content["items"]
    except Exception as error:
        while isinstance(error, ExceptionGroup):
            error = error.exceptions[0]
        score.errors[f"{type(error).__name__}: {error}"] += 1
    score.baskets_ok += last == len(ITEMS)


async def play(
    *, mode: str, sticky=False, stateless=False, handles=False, shoppers=10, stop_one=False
) -> Score:
    score = Score()
    async with cluster(sticky, stateless) as running:
        waiting = asyncio.Barrier(shoppers)

        async def halfway() -> None:
            """Everyone pauses with two items in the basket, then worker B is stopped."""
            if await waiting.wait() == 0:
                running.stop("B")
            await waiting.wait()

        # Without a limit, one shopper that never gets halfway would keep the others waiting.
        async with asyncio.timeout(60), asyncio.TaskGroup() as group:
            for _ in range(shoppers):
                step = halfway if stop_one else None
                group.create_task(shopper(running.url, mode, handles, score, step))
        score.sessions = len(running.proxy.owner)
    return score


async def play_all(setups: list[dict]) -> list[Score]:
    """Two setups at a time, so at most four worker processes run at once."""
    limit = asyncio.Semaphore(2)

    async def one(setup: dict) -> Score:
        async with limit:
            return await play(**setup)

    return await asyncio.gather(*map(one, setups))
