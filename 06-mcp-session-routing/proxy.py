"""A small load balancer for MCP over HTTP: round robin, or sticky on the session ID."""

import itertools
from contextlib import asynccontextmanager

import httpx2
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse, StreamingResponse
from starlette.routing import Route

SESSION = "mcp-session-id"
NOT_FORWARDED = {"content-length", "transfer-encoding", "connection"}


class Proxy:
    def __init__(self, workers: dict[str, str], sticky: bool) -> None:
        self.workers = workers
        self.sticky = sticky
        self.turn = itertools.cycle(workers)
        self.owner: dict[str, str] = {}  # session ID -> worker name
        self.client = httpx2.AsyncClient(timeout=None)
        self.app = Starlette(
            routes=[Route("/mcp", self.forward, methods=["GET", "POST", "DELETE"])],
            lifespan=self.lifespan,
        )

    @asynccontextmanager
    async def lifespan(self, _):
        async with self.client:
            yield

    def choose(self, session: str | None) -> list[str]:
        """Workers to try, best first. A sticky session has only one possible worker."""
        if self.sticky and session in self.owner:
            return [self.owner[session]]
        first = next(self.turn)
        return [first, *(name for name in self.workers if name != first)]

    async def forward(self, request: Request):
        body = await request.body()
        headers = {k: v for k, v in request.headers.items() if k not in NOT_FORWARDED}
        for name in self.choose(request.headers.get(SESSION)):
            outgoing = self.client.build_request(
                request.method, f"{self.workers[name]}/mcp", headers=headers, content=body
            )
            try:
                answer = await self.client.send(outgoing, stream=True)
            except httpx2.ConnectError:
                continue  # nothing was sent, so trying the next worker is safe
            if SESSION in answer.headers:
                self.owner[answer.headers[SESSION]] = name
            kept = {k: v for k, v in answer.headers.items() if k not in NOT_FORWARDED}
            return StreamingResponse(self.stream(answer), answer.status_code, kept)
        return PlainTextResponse("no worker available", 502)

    async def stream(self, answer: httpx2.Response):
        try:
            async for chunk in answer.aiter_raw():
                yield chunk
        finally:
            await answer.aclose()
