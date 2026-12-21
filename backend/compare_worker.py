"""Compute bounded comparisons in a disposable process."""

import json
import subprocess
import sys


def isolated(a, b, rules, large=False):
    payload = json.dumps([a, b, rules, large], ensure_ascii=False).encode()
    try:
        result = subprocess.run(
            [sys.executable, "-m", "backend.compare_worker"],
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=35 if large else 7,
            check=True,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise ValueError("Comparison rejected") from None
    return json.loads(result.stdout)


if __name__ == "__main__":
    import resource

    resource.setrlimit(resource.RLIMIT_AS, (768 * 1024**2, 768 * 1024**2))
    from .services import diff

    a, b, rules, large = json.load(sys.stdin)
    result = diff(a, b, **rules, large=large)
    if len(result["text"].encode()) > 16 * 1024**2:
        raise ValueError("Result too large")
    json.dump(result, sys.stdout, ensure_ascii=False)
