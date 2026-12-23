"""Shared by the forge modules."""
from __future__ import annotations

import json
import re


class ForgeError(Exception):
    """The forge did not give an answer the caller needs; str() says what and what to do."""


def slug_from_url(url: str) -> str:
    """owner/repo of an `origin` URL, as GitLab and GitHub write it."""
    slug = re.sub(r"^(ssh://git@[^/]+/|git@[^:]+:|https?://[^/]+/)", "", url)
    return re.sub(r"\.git$", "", slug)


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
