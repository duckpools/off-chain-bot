import os
import urllib.parse


def _check_url(name, url):
    """Stop unless url looks like http(s)://host[:port][/path]. The error names the variable, not its value.

    The host matters: helpers/generic_calls.py recognises node requests by the prefix node_url + "/", so a value
    without a host (e.g. "https://") would match every https URL.
    """
    try:
        parts = urllib.parse.urlsplit(url)
        parts.port  # raises ValueError for a port that is not a number
    except ValueError:
        parts = None
    # "?" and "#" are checked as characters because urlsplit reports an empty query or fragment as "".
    if parts is None or parts.scheme not in ("http", "https") or not parts.hostname or "?" in url or "#" in url:
        raise RuntimeError(f'{name} is not a valid URL: it must look like "http://host:port" (value not shown)')
    return url


# Set Constants Here
# Each operator points the bot at their own node, so the node URL comes from the environment, like the API key.
# There is no default, because every operator runs their own node.
# A trailing "/" is dropped because the URL is joined as node_url + "/path".
node_url = os.environ.get("NODE_URL", "").strip().rstrip("/")
if not node_url:
    raise RuntimeError('NODE_URL is not set: export the URL of your Ergo node, e.g. NODE_URL="http://localhost:9053"')
node_url = _check_url("NODE_URL", node_url)
# The public explorer is the default; EXPLORER_URL overrides it. A value that is empty once spaces and "/" are
# dropped counts as unset, the same as for NODE_URL.
explorer_url = _check_url("EXPLORER_URL", os.environ.get("EXPLORER_URL", "").strip().rstrip("/")
                          or "https://api.ergoplatform.com/api/v1")
headers = {
    "api_key": os.environ["API_KEY"]
}
node_pass = os.environ["WALLET_PASS"]
node_address = "9gf5qJKw3wD99NbsjnXD32Wek8LPbVMn2rxWp39ftiPLDkcKJu4"
AUTOMATIC_PROCESSING_ENABLED = True
