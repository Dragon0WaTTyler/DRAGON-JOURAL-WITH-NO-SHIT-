"""Provider-free CLI/process fixture. Never imports or invokes a model client."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

root = Path(os.environ["DRAGON_STUB_DIRECTORY"])
root.mkdir(parents=True, exist_ok=True)
role = sys.argv[1] if len(sys.argv) == 2 and sys.argv[1] in {"child", "grandchild"} else "parent"
(root / f"{role}-{os.getpid()}.pid").write_text(str(os.getpid()))
mode = os.environ.get("DRAGON_STUB_MODE", "tree")
print("STDOUT_BEFORE_TIMEOUT " + role, flush=True)
print("STDERR_BEFORE_TIMEOUT " + role, file=sys.stderr, flush=True)
print("DRAGON_API_KEY=" + os.environ.get("DRAGON_API_KEY", "fixture"), file=sys.stderr, flush=True)
print("Bearer fake-bearer-provider-secret", file=sys.stderr, flush=True)
print(json.dumps({"password": "fake-json-provider-secret"}), file=sys.stderr, flush=True)
if role == "parent":
    args = sys.argv
    output = (Path(args[args.index("--output-last-message") + 1]) if "--output-last-message" in args else
              Path(os.environ["DRAGON_STUB_RESPONSE"]) if os.environ.get("DRAGON_STUB_RESPONSE") else None)
    if output and mode in {"partial", "complete_timeout", "nonzero", "success"}:
        if mode == "partial":
            output.write_text('{"password":"fake-json-provider-secret","partial":', encoding="utf-8")
        else:
            output.write_bytes(Path(os.environ["DRAGON_STUB_RESPONSE_SOURCE"]).read_bytes())
    if mode == "success":
        raise SystemExit(0)
    if mode == "nonzero":
        raise SystemExit(4)
if role != "grandchild":
    subprocess.Popen([sys.executable, __file__, "child" if role == "parent" else "grandchild"])
while True:
    time.sleep(0.1)
