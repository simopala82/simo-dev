"""What the Azure Boards scripts in this folder share: the project a ticket prefix stands for, reading a work item, and
changing it. The REST calls, the sign-in and its errors are those of lib/azure_devops.py.

A ticket key is `<PREFIX>-<N>`, N the number of the work item. The project is the `url` of the prefix in tracker.json.
Numbers are unique in an organization, not in a project, so an item of another project is refused, not read or changed."""
from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import azure_devops as az  # noqa: E402
import tracker_config  # noqa: E402
from forges import azure  # noqa: E402

KEY_RE = re.compile(r"([A-Z][A-Z0-9]+)-([0-9]+)")
GUID_RE = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)
COMMENTS_VERSION = "7.1-preview.4"


class UsageError(Exception):
    """Wrong arguments or settings; nothing was asked to Azure DevOps."""


def project_of(prefix: str) -> str:
    """The slug `organization/project/` lib/azure_devops.py takes, the repo left empty."""
    url = str(tracker_config.get_entry(prefix, tracker_config.config_path()).get("url") or "")
    # The address of a repo named `-` in that project: the forge module knows the forms of the host.
    slug = azure.slug_from_url(url.rstrip("/") + "/_git/-") if url.startswith("https://") else None
    if not slug or slug.split("/")[1] == "-" or GUID_RE.fullmatch(slug.split("/")[1]):  # items carry the project's name
        raise UsageError(f"{prefix} has no usable project address, with the name of the project: run `tracker_config.py set {prefix} url "
                         "https://dev.azure.com/<organization>/<project>`")
    return slug.removesuffix("-")


def ticket(key: str) -> tuple[str, str]:
    """(slug of the project, number of the work item)."""
    match = KEY_RE.fullmatch(key)
    if not match:
        raise UsageError(f"{key!r} is not a <PREFIX>-<N> ticket key")
    return project_of(match[1]), match[2]


def web_url(slug: str, number: str | int) -> str:
    org, project, _ = map(quote, slug.split("/"))
    return f"https://{azure.HOST}/{org}/{project}/_workitems/edit/{number}"


def get_item(slug: str, number: str) -> dict:
    item = az.request("GET", slug, f"wit/workitems/{number}", {"$expand": "relations"})
    wanted, found = slug.split("/")[1], item["fields"]["System.TeamProject"]
    if found.casefold() != wanted.casefold():
        raise az.AzureError(f"work item {number} belongs to the project `{found}`, not to `{wanted}`: nothing done")
    return item


def write(method: str, slug: str, path: str, **kwargs) -> dict:
    try:
        return az.request(method, slug, path, **kwargs)
    except az.NoAnswer as e:
        raise az.AzureError(f"{e}. It may have gone through: look at the project before you try again") from None


def set_field(slug: str, item: dict, field: str, value: str) -> dict:
    """The item after the change. The server refuses it when the item is no longer the one that was read."""
    body = [{"op": "test", "path": "/rev", "value": item["rev"]}, {"op": "add", "path": f"/fields/{field}", "value": value}]
    return write("PATCH", slug, f"wit/workitems/{item['id']}", body=body)


def read_body(path: str) -> str:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise UsageError(f"cannot read {path}: {e}") from None
    if not text.strip():
        raise UsageError(f"{path} is empty")
    return text


def run(main) -> int:
    """main(arguments) with its exit codes: 1 wrong arguments or settings, 3 Azure DevOps refused or gave no usable answer."""
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    name = Path(sys.argv[0]).stem
    try:
        return main(sys.argv[1:])
    except UsageError as e:
        print(f"{name}: {e}", file=sys.stderr)
        return 1
    except az.AzureError as e:
        print(f"{name}: {e}", file=sys.stderr)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError) as e:
        print(f"{name}: unexpected answer from Azure DevOps: {e!r}", file=sys.stderr)
    return 3
