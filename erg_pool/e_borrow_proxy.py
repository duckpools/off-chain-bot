import json

from consts import TX_FEE, MAX_BORROW_TOKENS, SIG_USD_ID, ERG_USD_DEX_NFT, SIG_RSV_ID, ERG_RSV_DEX_NFT, MIN_BOX_VALUE, \
    DOUBLE_SPENDING_ATTEMPT, DEFAULT_BUFFER, RSN_ID, ERG_RSN_DEX_NFT, rsADA_ID, ERG_rsADA_DEX_NFT, \
    MAX_DOUBLE_SPEND_RETRIES
from helpers.job_helpers import job_processor, latest_pool_info
from helpers.node_calls import tree_to_address, box_id_to_binary, sign_tx, current_height
from helpers.platform_functions import get_dex_box, get_parent_box, get_head_child, \
    get_pool_param_box
from helpers.serializer import encode_int_tuple, encode_long, encode_long_pair
from logger import set_logger

logger = set_logger(__name__)


def process_borrow_proxy_box_v1(pool, box, latest_tx, fee=TX_FEE, retry=0):
    erg_pool_box, borrowed = latest_pool_info(pool, latest_tx)

    held_token_in_proxy = box["assets"][0]
    if (held_token_in_proxy["tokenId"]) == SIG_USD_ID:
        dex_box = get_dex_box(ERG_USD_DEX_NFT)
    elif (held_token_in_proxy["tokenId"]) == SIG_RSV_ID:
        dex_box = get_dex_box(ERG_RSV_DEX_NFT)
    elif (held_token_in_proxy["tokenId"]) == RSN_ID:
        dex_box = get_dex_box(ERG_RSN_DEX_NFT)
    elif (held_token_in_proxy["tokenId"]) == rsADA_ID:
        dex_box = get_dex_box(ERG_rsADA_DEX_NFT)
    else:
        dex_box = None

    if not dex_box:
        logger.debug("No Dex Box Found")
        # Nothing was sent for this box: hand latest_tx on, so the next job still builds on this run's last pool tx.
        return latest_tx

    parent_interest_box = get_parent_box(pool["parent"], pool["PARENT_NFT"])
    head_child_interest_box = get_head_child(pool["child"], pool["CHILD_NFT"], pool["parent"], pool["PARENT_NFT"])

    if not head_child_interest_box or not parent_interest_box:
        logger.warning("No Interest Box Found")
        return latest_tx

    child_interest_length = len(json.loads(head_child_interest_box["additionalRegisters"]["R4"]["renderedValue"]))
    parent_interest_length = len(json.loads(parent_interest_box["additionalRegisters"]["R4"]["renderedValue"]))
    user_tree = box["additionalRegisters"]["R4"]["renderedValue"]
    amount_to_borrow = int(box["additionalRegisters"]["R5"]["renderedValue"])
    final_borrowed = borrowed + amount_to_borrow
    pool_param_box = get_pool_param_box(pool["parameter"], pool["PARAMETER_NFT"])
    net_height = current_height() - 20

    transaction_to_sign = \
        {
            "requests": [
                {
                    "address": pool["pool"],
                    "value": erg_pool_box["value"] - amount_to_borrow,
                    "assets": [
                        {
                            "tokenId": erg_pool_box["assets"][0]["tokenId"],
                            "amount": erg_pool_box["assets"][0]["amount"]
                        },
                        {
                            "tokenId": erg_pool_box["assets"][1]["tokenId"],
                            "amount": erg_pool_box["assets"][1]["amount"]
                        },
                        {
                            "tokenId": erg_pool_box["assets"][2]["tokenId"],
                            "amount": MAX_BORROW_TOKENS - final_borrowed
                        },
                    ],
                    "registers": {
                    }
                },
                {
                    "address": pool["collateral"],
                    "value": MIN_BOX_VALUE + 3 * MIN_BOX_VALUE,
                    "assets": [
                        {
                            "tokenId": held_token_in_proxy["tokenId"],
                            "amount": held_token_in_proxy["amount"]
                        },
                        {
                            "tokenId": erg_pool_box["assets"][2]["tokenId"],
                            "amount": amount_to_borrow
                        },
                    ],
                    "registers": {
                        "R4": box["additionalRegisters"]["R4"]["serializedValue"],
                        "R5": encode_int_tuple([parent_interest_length, child_interest_length - 1]),
                        "R6": box["additionalRegisters"]["R7"]["serializedValue"],
                        "R7": box["additionalRegisters"]["R8"]["serializedValue"],
                        "R8": box["additionalRegisters"]["R9"]["serializedValue"],
                        "R9": encode_long_pair(net_height + pool["proxy_forced_liquidation"], DEFAULT_BUFFER)
                    }
                },
                {
                    "address": tree_to_address(user_tree),
                    "value": amount_to_borrow,
                    "assets": [
                    ],
                    "registers": {
                        "R4": "0e20" + box["boxId"]
                    }
                }
            ],
            "fee": fee,
            "inputsRaw":
                [box_id_to_binary(erg_pool_box["boxId"]), box_id_to_binary(box["boxId"])],
            "dataInputsRaw":
                [box_id_to_binary(dex_box["boxId"]), box_id_to_binary(parent_interest_box["boxId"]),
                 box_id_to_binary(head_child_interest_box["boxId"]), box_id_to_binary(pool_param_box["boxId"])]
        }

    logger.debug("Signing Transaction: %s", json.dumps(transaction_to_sign))
    tx_id = sign_tx(transaction_to_sign)

    obj = {"txId": tx_id,
           "finalBorrowed": final_borrowed}

    if tx_id != -1 and tx_id != DOUBLE_SPENDING_ATTEMPT:
        logger.info("Successfully submitted transaction with ID: %s", tx_id)
    elif tx_id == DOUBLE_SPENDING_ATTEMPT:
        if retry >= MAX_DOUBLE_SPEND_RETRIES:
            # No refund: an input (this proxy box or the pool box) is already spent by a pending transaction, often
            # our own borrow from an earlier block. If the proxy box stays unspent, a later run tries it again.
            logger.warning("Double spending attempt, giving up on proxy box %s after %d retries", box["boxId"],
                           retry)
            return latest_tx
        logger.info("Double spending attempt, trying again with fee: %s", str(fee + 120))
        print("Double spending attempt, trying again with higher fee")
        return process_borrow_proxy_box_v1(pool, box, latest_tx, fee=fee + 120, retry=retry + 1)
    else:
        logger.debug("Failed to submit transaction, attempting to refund")
        transaction_to_sign = \
            {
                "requests": [
                    {
                        "address": tree_to_address(user_tree),
                        "value": box["value"] - TX_FEE,
                        "assets": [
                            {
                                "tokenId": box["assets"][0]["tokenId"],
                                "amount": box["assets"][0]["amount"]
                            }
                        ],
                        "registers": {
                            "R4": "0e20" + box["boxId"]
                        }
                    }
                ],
                "fee": TX_FEE,
                "inputsRaw":
                    [box_id_to_binary(box["boxId"])],
                "dataInputsRaw":
                    [box_id_to_binary(dex_box["boxId"]), box_id_to_binary(head_child_interest_box["boxId"])]
            }

        logger.debug("Signing Transaction: %s",  json.dumps(transaction_to_sign))
        tx_id = sign_tx(transaction_to_sign)
        if tx_id != -1:
            logger.info("Successfully submitted refund transaction with ID: %s",  tx_id)
        else:
            logger.warning("Failed to process or refund transaction object: %s Failed Refund txID quoted as: %s",
                           json.dumps(transaction_to_sign), tx_id)
        return latest_tx
    return obj


def process_borrow_proxy_box_v2(pool, box, latest_tx, fee=TX_FEE):
    return process_borrow_proxy_box_v1(pool, box, latest_tx, fee=fee)


def e_borrow_proxy_job(pool, curr_tx_obj):
    return job_processor(pool, pool["proxy_borrow"], curr_tx_obj, process_borrow_proxy_box_v1, process_borrow_proxy_box_v2,"borrow", 1535250)
