"""Stand-in for the opencode CLI. Usage: fake_opencode.py SCENARIO [cli arguments]."""

import json
import os
import sys
from pathlib import Path


def emit(kind, **part):
    print(json.dumps({"type": kind, "part": {"messageID": "m1", **part}}))


def finish(reason):
    tokens = {
        "input": 60,
        "output": 10,
        "reasoning": 2,
        "cache": {"read": 40, "write": 5},
    }
    emit("step_finish", reason=reason, tokens=tokens, cost=0.01)


def main() -> int:
    scenario, args = sys.argv[1], sys.argv[2:]
    if args == ["--version"]:
        print("2.0.1" if scenario == "v2" else "1.19.6")
        return 0
    if args[0] == "models":
        print("deepseek/deepseek-flash\nopencode/big-pickle\nnot a model")
        return 0
    seen = {"args": args, "env": dict(os.environ), "prompt": sys.stdin.read()}
    Path("seen.json").write_text(json.dumps(seen))
    Path(os.environ["XDG_DATA_HOME"]).mkdir(parents=True)
    (Path(os.environ["XDG_DATA_HOME"]) / "session.db").write_text("transcript")
    if scenario == "error":
        error = {"data": {"message": "Bad key", "statusCode": 401}}
        print(json.dumps({"type": "error", "error": error}))
        return 1
    tool = "shell" if scenario == "escape" else "read"
    emit("tool_use", tool=tool, state={"status": "completed"})
    emit("tool_use", tool="bash", state={"status": "error"})
    emit("text", text="Checking first")
    finish("tool-calls")
    if scenario != "unfinished":
        print(json.dumps({"type": "text", "part": {"messageID": "m2", "text": "Done"}}))
        finish("stop")
    return 0


if __name__ == "__main__":
    sys.exit(main())
