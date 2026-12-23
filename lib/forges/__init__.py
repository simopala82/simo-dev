"""The forges simo-dev can open and follow an MR/PR on, one module each.

A module only describes its forge: names, the argv of each CLI call, how to read the answer. Running the
call, retries, stops and the pre-push guard stay in the callers (lib/mr_create.py, lib/mr_followup.py,
lib/check_mr_state.py, lib/detect_remote.py, lib/flow_telemetry.py), the same for every forge.

To add a forge: write its module with everything below, add it to FORGES. lib/tests/test_forges.py checks
that nothing is missing.

  NAME CLI            the forge.json type, the binary
  NOUN MARK NUMBER_KEY  "MR" "!" "iid": in messages, and the key mr_followup.py detect prints the number under
  OPEN_STATE          the state of an open MR/PR, as the CLI prints it
  STATE_FROM_GUARD    detect asks check_mr_state.py for the state (True) or trusts the view (False)
  SELF_HOSTED         other hosts can run it, so forge.json can name it (lib/forge_config.py)
  CREATE_HINT         the command that opens an MR/PR by hand
  NOT_FOUND_MARKERS   lowercase stderr fragments that mean "no MR/PR", as opposed to "could not ask"
  api_host(name, loose)  the API host when `name` is a host of this forge, else ""; loose: a weaker match, tried last
  slug_from_url(url)  the repo an `origin` URL names, as `api_host`'s API wants it; None when it names none
  view_argv(ref)      view_fields(data) -> {source, draft, url, base, number, state}
  state_argv(ref, slug)  prints JSON with a string `state`
  create_argv(call, title, body_file, source, target, draft)  may ask the forge through `call`; ForgeError = not created
  draft_argv(branch)  mark as Draft
  open_list_argv(branch)  lists the open ones of a head branch; None when a branch can have one at most
  open_list(data) -> [(number, url)]
  url_argv(url)       JSON view from a web URL; None when the URL is not this forge's
  url_state(data) -> (open|merged|closed or "", merge timestamp or "", source branch or "")
  pipeline_argv(repo, branch, number)  comments_argv(slug, number, host)  [script in lib/, *args]
  merge_info(call, slug, number, host) -> {source, url, state, sha, pipeline, merge_sha, run, notes}
                      pipeline may be "" unless open; run: the merge argv, [] unless open

Outside the interface: `azure.canonical_url`, which detect_remote.py and repo_identity.py call on every `origin`, since one
Azure repo has several addresses.

`call(*argv)` returns a CompletedProcess, or None when the binary cannot run.
"""
from . import azure, github, gitlab
from .base import ForgeError

FORGES = {f.NAME: f for f in (gitlab, github, azure)}

__all__ = ["FORGES", "ForgeError"]
