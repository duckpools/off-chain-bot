import time

import requests

from consts import REQUEST_DELAY, REQUEST_DELAY_MAX, HTTP_TIMEOUT
from client_consts import headers, node_url
from logger import set_logger

logger = set_logger(__name__)

# Failures worth asking again: the request never got a full answer (connection refused or dropped, timeout).
# Anything else (e.g. a malformed URL) will fail the same way every time.
RETRYABLE_ERRORS = (requests.exceptions.ConnectionError, requests.exceptions.Timeout,
                    requests.exceptions.ChunkedEncodingError)


def _is_retryable_status(status_code):
    """Rate limiting (429) and server errors (5xx) may pass; other 4xx answers will not change on a retry."""
    return status_code == 429 or 500 <= status_code < 600


def _backoff(retry, delay):
    """Seconds to wait before retry number `retry` (1, 2, ...): delay, 2 * delay, 4 * delay, ... capped."""
    return min(REQUEST_DELAY_MAX, delay * 2 ** (retry - 1))


def _headers_for(url, headers):
    """Only the configured node may receive the API key."""
    if url.startswith(node_url.rstrip("/") + "/"):
        return headers
    return {k: v for k, v in (headers or {}).items() if k.lower() != "api_key"}


def get_request(url, headers=headers, max_retries=5, delay=REQUEST_DELAY):
    """
    Perform an HTTP GET request with a timeout, retrying network errors, 429 and 5xx with exponential backoff.

    :param url: The URL to send the GET request to.
    :param headers: The headers to include in the GET request.
    :param max_retries: The maximum number of attempts before giving up.
    :param delay: Seconds before the first retry (doubled for each further retry, capped at REQUEST_DELAY_MAX).
    :return: The response object, 404 if the status code is 404, or None if no valid response was obtained.
    """
    headers = _headers_for(url, headers)
    for attempt in range(max_retries):
        if attempt > 0:
            time.sleep(_backoff(attempt, delay))  # only between attempts: no pointless wait after the last one
        try:
            response = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
        except RETRYABLE_ERRORS as e:
            logger.warning(f"Attempt {attempt + 1}: Network error (connection or timeout) for URL: {url} - {e}")
            continue
        except requests.exceptions.RequestException as e:
            logger.error(f"Request error for URL: {url} - {e}")
            return None
        if response.status_code == 200:
            return response
        if response.status_code == 404:
            return 404
        if not _is_retryable_status(response.status_code):
            logger.error(f"HTTP {response.status_code} for URL: {url}, not retrying")
            return None
        logger.warning(f"Attempt {attempt + 1}: Failed to get a valid response for URL: {url}")
    logger.error(f"Failed to get a valid response after {max_retries} attempts for URL: {url}")
    return None
