import os
from urllib.parse import urlsplit

# The node URL comes from the environment, so each operator points the bot at their own node without editing this file.
# There is no default: the bot must not guess which node to use.
node_url = os.environ.get("NODE_URL", "").strip().rstrip("/")
if urlsplit(node_url).scheme not in ("http", "https") or not urlsplit(node_url).hostname:
    raise RuntimeError('Set NODE_URL to the URL of your Ergo node, for example "http://localhost:9053"')

# Set Constants Here
explorer_url = "https://api.ergoplatform.com/api/v1"
headers = {
    "api_key": os.environ["API_KEY"]
}
node_pass = os.environ["WALLET_PASS"]
node_address = "9i9RhfdHQA2bHA8GqWKkYevp3nozASRjJfFkh29utjNL9gqE7Q7"
setup_on = False
add_liquidation_boxes_on = False
