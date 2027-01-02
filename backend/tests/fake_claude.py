"""Stand-in for the claude CLI. Usage: fake_claude.py SCENARIO [cli arguments]."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "claude"
FLAGS = (
    "--output-format --verbose --no-session-persistence --resume --strict-mcp-config "
    "--setting-sources --permission-prompts --permission-mode --tools --model --effort"
)


def main() -> int:
    scenario, args = sys.argv[1], sys.argv[2:]
    if args == ["--version"]:
        print("2.0.0 (Claude Code)" if scenario == "old" else "2.1.358 (Claude Code)")
    elif args == ["--help"]:
        drop = "--permission-prompts" if scenario == "noflag" else ""
        print(FLAGS.replace(drop, "") if drop else FLAGS)
    elif args[-2:] == ["auth", "status"]:
        method, api = {
            "subscription": ("claude.ai", "firstParty"),
            "oauth": ("oauth_token", "firstParty"),
            "cloud": ("third_party", "bedrock"),
            "none": ("none", "firstParty"),
            "novel": ("something_new", "firstParty"),
        }.get(scenario, ("api_key", "firstParty"))
        print(
            json.dumps(
                {
                    "loggedIn": method != "none",
                    "authMethod": method,
                    "apiProvider": api,
                    "email": "person@example.com",
                    "orgName": "Private Org",
                    "subscriptionType": "max",
                }
            )
        )
    else:
        sys.stdin.read()
        if scenario == "hang":
            child = subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(60)"]
            )
            Path("child.pid").write_text(f"{os.getpid()} {child.pid}")
            time.sleep(60)
        sys.stdout.write((FIXTURES / f"{scenario}.jsonl").read_text())
        sys.stdout.flush()
        if scenario == "extra_tool":
            time.sleep(60)  # Only a kill ends this run.
    return 0


if __name__ == "__main__":
    sys.exit(main())
