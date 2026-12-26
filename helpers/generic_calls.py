import time

import requests

from consts import REQUEST_DELAY, HTTP_TIMEOUT
from client_consts import headers, node_url
from logger import set_logger

logger = set_logger(__name__)


def _headers_for(url, headers):
    """Only the configured node may receive the API key."""
    if url.startswith(node_url.rstrip("/") + "/"):
        return headers
    return {k: v for k, v in (headers or {}).items() if k.lower() != "api_key"}


def get_request(url, headers=headers, max_retries=5, delay=REQUEST_DELAY):
    """
    Perform an HTTP GET request with a timeout. Network errors, 429 and 5xx answers are retried with a growing delay.

    :param url: The URL to send the GET request to.
    :param headers: The headers to include in the GET request.
    :param max_retries: The maximum number of attempts before giving up.
    :param delay: Seconds before the first retry, doubled for each further retry.
    :return: The response object, 404 if the status code is 404, or None if there was no valid response.
    """
    headers = _headers_for(url, headers)
    for attempt in range(max_retries):
        if attempt > 0:
            time.sleep(delay * 2 ** (attempt - 1))
        try:
            response = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout,
                requests.exceptions.ChunkedEncodingError) as e:
            logger.warning(f"Attempt {attempt + 1}: Network error for URL: {url} - {e}")
            continue
        if response.status_code == 200:
            return response
        if response.status_code == 404:
            return 404
        if response.status_code != 429 and response.status_code < 500:
            logger.error(f"HTTP {response.status_code} for URL: {url}, not retrying")
            return None
        logger.warning(f"Attempt {attempt + 1}: Failed to get a valid response for URL: {url}")
    logger.error(f"Failed to get a valid response after {max_retries} attempts for URL: {url}")
    return None
