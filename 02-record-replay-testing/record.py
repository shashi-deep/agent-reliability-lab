"""Make a new recording with a real model behind any OpenAI-compatible endpoint.

uv run python 02-record-replay-testing/record.py --model MODEL_NAME [--url http://localhost:1234/v1]
"""

import argparse
import json
import urllib.request
from pathlib import Path

from agent import QUESTION, Agent
from tape import Recorder

TAPE = Path(__file__).parent / "tapes" / "checkout.json"


def chat_client(url: str, model: str):
    def chat(messages: list, tools: list) -> dict:
        body = {"model": model, "messages": messages, "tools": tools, "temperature": 0}
        request = urllib.request.Request(
            f"{url}/chat/completions",
            json.dumps(body).encode(),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=180) as response:
            reply = json.load(response)["choices"][0]["message"]
        kept = {"role": "assistant", "content": reply.get("content") or ""}
        if reply.get("tool_calls"):
            kept["tool_calls"] = [
                {"id": c["id"], "type": "function", "function": c["function"]}
                for c in reply["tool_calls"]
            ]
        return kept

    return chat


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--url", default="http://localhost:1234/v1")
    args = parser.parse_args()
    recorder = Recorder()
    answer = Agent().run(QUESTION, recorder, chat_client(args.url, args.model))
    recorder.save(TAPE)
    total = sum(event["took_ms"] for event in recorder.events)
    print(f"{len(recorder.events)} calls, {total} ms\n{answer}")


if __name__ == "__main__":
    main()
