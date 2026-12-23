"""Run the testkit on healthy servers, then on one server with planted faults, one at a time.

uv run python 07-mcp-server-testkit/demo.py
"""

import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from faults import EXPECTED
from testkit import Limits, Report, run_checks, show

SERVERS = Path(__file__).parent / "servers"
LIMITS = Limits(timeout=2.5, slow=0.8, exit_seconds=2)


def check(server: str, *arguments: str, limits: Limits = LIMITS) -> Report:
    return run_checks([sys.executable, str(SERVERS / server), *arguments], limits, {})


def main() -> None:
    patient = Limits(timeout=20)
    print("Healthy server, official SDK")
    show(check("sdk_server.py", limits=patient))
    os.environ["NOISY"] = "1"
    noisy = check("sdk_server.py", limits=patient)
    print(f"\nSame server, but its tool calls print(): failed checks {noisy.failed}")
    print(f"Healthy server without an SDK: failed checks {check('faulty_server.py').failed}")

    print(f"\n{'fault':<24}finding")
    with ThreadPoolExecutor(4) as pool:
        reports = pool.map(lambda fault: check("faulty_server.py", fault), EXPECTED)
        for fault, report in zip(EXPECTED, reports, strict=True):
            for name, problems in report.findings.items():
                for problem in problems:
                    print(f"{fault:<24}{name}: {problem[:100]}")


if __name__ == "__main__":
    main()
