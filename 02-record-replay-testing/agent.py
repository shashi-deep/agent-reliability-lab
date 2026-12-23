"""A small tool-calling agent. All services, alerts and deploys are invented.

The options on `Agent` are the kind of thing people change without thinking about the agent.
"""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime

DEPLOYS = {
    "checkout": [
        {"version": "v41", "at": "09:10", "change": "new tax rounding"},
        {"version": "v42", "at": "13:55", "change": "database pool size 50 to 5"},
    ],
    "search": [{"version": "v7", "at": "08:00", "change": "copy update"}],
}


def get_alert(service: str) -> str:
    alert = {"service": service, "error_rate": "18%", "since": "14:02", "error": "pool timeout"}
    return json.dumps(alert)


def recent_deploys(service: str) -> str:
    return json.dumps(DEPLOYS.get(service, []))


TOOLS = {"get_alert": get_alert, "recent_deploys": recent_deploys}
DESCRIPTIONS = {
    "get_alert": "Get the open alert for a service: error rate, start time and error text.",
    "recent_deploys": "List today's deploys of a service, with time and change.",
}
SYSTEM = (
    "You help the engineer on call. Look at the alert first, then at recent deploys, one tool at "
    "a time. Then answer in one sentence: the likely cause and the version to roll back."
)
QUESTION = "checkout is failing. What is the likely cause?"


@dataclass
class Agent:
    system: str = SYSTEM
    descriptions: dict = field(default_factory=lambda: dict(DESCRIPTIONS))
    max_model_calls: int = 6
    max_result_chars: int = 2_000
    service_suffix: str = ""
    add_clock: bool = False

    def specs(self) -> list[dict]:
        parameters = {
            "type": "object",
            "properties": {"service": {"type": "string"}},
            "required": ["service"],
        }
        return [
            {
                "type": "function",
                "function": {"name": name, "description": text, "parameters": parameters},
            }
            for name, text in self.descriptions.items()
        ]

    def run(self, question: str, tape, chat=None) -> str:
        """`chat(messages, tools)` is only needed when recording."""
        system = self.system
        if self.add_clock:
            system += f" The time is {datetime.now(UTC).isoformat()}."
        messages = [{"role": "system", "content": system}, {"role": "user", "content": question}]
        for _ in range(self.max_model_calls):
            request = {"messages": messages, "tools": self.specs()}
            reply = tape.call("model", request, lambda r=request: chat(**r))
            messages.append(reply)
            if not reply.get("tool_calls"):
                return reply["content"]
            for call in reply["tool_calls"]:
                name = call["function"]["name"]
                args = json.loads(call["function"]["arguments"])
                args = {key: value + self.service_suffix for key, value in args.items()}
                request = {"name": name, "args": args}
                result = tape.call("tool", request, lambda n=name, a=args: TOOLS[n](**a))
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": result[: self.max_result_chars],
                    }
                )
        return "Stopped: too many steps."
