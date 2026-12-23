"""Shared by the forge modules."""
from __future__ import annotations

import json


class ForgeError(Exception):
    """The forge did not give an answer the caller needs; str() says what and what to do."""


def ask_json(call, *argv: str) -> dict:
    """The JSON object `argv` prints; ForgeError on anything else."""
    res = call(*argv)
    what = " ".join(argv[:3])
    if res is None:
        raise ForgeError(f"{what} could not run")
    try:
        # strict=False: glab can print raw control characters
        data = json.loads(res.stdout, strict=False) if res.returncode == 0 else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        cause = " ".join((res.stderr or "").split())
        raise ForgeError(f"{what} failed (rc {res.returncode}): {cause or 'no JSON object'}")
    return data
