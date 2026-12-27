import json

import requests

from consts import ERROR, DOUBLE_SPENDING_ATTEMPT, HTTP_OK, HTTP_NOT_FOUND, HTTP_TIMEOUT
from client_consts import node_url, headers, node_pass
from helpers.generic_calls import logger, get_request
from helpers.tx_check import check_inputs


def unlock_wallet():
    response = requests.post(f"{node_url}/wallet/unlock", json={"pass": node_pass}, headers=headers,
                             timeout=HTTP_TIMEOUT)
    logger.debug(f"Unlock wallet response status code: {response.status_code}")
    return response.status_code


def current_height():
    return json.loads(get_request(node_url + "/blocks/lastHeaders/1").text)[0]['height']


def tree_to_address(addr):
    return json.loads(get_request(node_url + "/utils/ergoTreeToAddress/" + addr).text)["address"]


class BoxNotFound(Exception):
    """The node answered that it has no unspent box with this ID."""


def box_id_to_binary(box_id):
    response = get_request(node_url + "/utxo/withPool/byIdBinary/" + box_id)
    if response == HTTP_NOT_FOUND:
        raise BoxNotFound(box_id)
    return json.loads(response.text)["bytes"]


def sign_tx(tx, from_wallet=False):
    """
    Signs a transaction by sending it to the node, then logs and returns the response.

    This function makes a POST request to the "/wallet/transaction/send" endpoint of the node with
    the given transaction. It logs the full text of the response and its status code, and then prints them.
    If the response text contains "Double spending attempt", it returns a predefined error code for that.
    If the node refuses the transaction, it returns a generic error code.
    If the status code is 200, it returns the response text parsed as JSON.

    Without a clear answer from the node the transaction may or may not have been sent, so the caller must neither
    resend nor refund. That case raises an exception: the job skips the order and leaves it for a later block.

    :param tx: The transaction to be signed and sent.
    :param from_wallet: True only for transactions that are meant to spend from the node's own wallet. All others are
        sent only if they spend nothing but boxes of the pools and their users.
    :return: The parsed JSON response if successful, or an error code if not.
    :raises ForeignInput: If the transaction spends another box.
    :raises Exception: On a timeout, connection error, server error or unreadable answer.
    """
    if not from_wallet:
        check_inputs(tx["inputsRaw"])
    res = requests.post(node_url + "/wallet/transaction/send", json=tx, headers=headers, timeout=HTTP_TIMEOUT)

    logger.debug("Request Response: %s", res.text)
    print(res.text)
    print(res.status_code)

    if "Double spending attempt" in res.text:
        return DOUBLE_SPENDING_ATTEMPT
    # "Ask timed out" is a timeout inside the node while it hands the transaction to its mempool.
    if res.status_code >= 500 or "Ask timed out" in res.text:
        raise RuntimeError(f"No clear answer from the node: HTTP {res.status_code} {res.text}")
    if res.status_code != HTTP_OK:
        return ERROR

    return json.loads(res.text)


def first_output_from_mempool_tx(tx):
    """
    Get the first output of a specific transaction from mempool.

    The function sends a GET request to retrieve a list of unconfirmed transactions.
    It then iterates over these transactions looking for the one matching the given ID.
    If found, it returns the first output of this transaction.

    :param tx: The ID of the transaction to search for.
    :return: The first output of the transaction if found, None otherwise.
    """

    try:
        response = get_request(node_url + "/transactions/unconfirmed?limit=100&offset=0")
        transactions = json.loads(response.text)
    except (requests.exceptions.RequestException, json.JSONDecodeError) as e:
        logger.error("Error while getting unconfirmed transactions: %s", e)
        return None

    for transaction in transactions:
        if transaction["id"] == tx:
            return transaction["outputs"][0]

    logger.info("No transaction found with id: %s", tx)
    return None


def get_box_from_id(box_id):
    """
    Get the UTXO box by its ID.

    The function sends a GET request to retrieve the UTXO box by its ID.

    :param box_id: The ID of the UTXO box to retrieve.
    :return: The UTXO box if found, None if not found, or an error code if an error occurred.
    """
    try:
        response = get_request(f"{node_url}/utxo/byId/{box_id}")

        if response == HTTP_NOT_FOUND:
            logger.warning(f"Box not found with ID: {box_id}")
            return None

        return json.loads(response.text)
    except requests.exceptions.RequestException as e:
        logger.error(f"Error while getting box by ID: {e}")
        return ERROR
    except json.JSONDecodeError as e:
        logger.error(f"Error while decoding response: {e}")
        return ERROR

def generate_dummy_script(node_address):
    script_payload = {
        "source": f"PK(\"{node_address}\") && HEIGHT >= -1"
    }
    try:
        # Making the POST request
        response = requests.post(f"{node_url}/script/p2sAddress", json=script_payload, headers=headers,
                                 timeout=HTTP_TIMEOUT)

        # Checking if the request was successful
        if response.status_code == 200:
            # Parse the JSON response
            parsed_response = json.loads(response.text)
            return parsed_response["address"]

        else:
            print(f"Error: Received status code {response.status_code}")
            print(f"Message: {response.text}")
            return None

    except requests.RequestException as e:
        print(f"An error occurred while making the request: {e}")
        return None

def generate_dummy_script_liquidations(node_address):
    script_payload = {
        "source": f"PK(\"{node_address}\") && HEIGHT >= -1055"
    }
    try:
        # Making the POST request
        response = requests.post(f"{node_url}/script/p2sAddress", json=script_payload, headers=headers,
                                 timeout=HTTP_TIMEOUT)

        # Checking if the request was successful
        if response.status_code == 200:
            # Parse the JSON response
            parsed_response = json.loads(response.text)
            return parsed_response["address"]

        else:
            print(f"Error: Received status code {response.status_code}")
            print(f"Message: {response.text}")
            return None

    except requests.RequestException as e:
        print(f"An error occurred while making the request: {e}")
        return None