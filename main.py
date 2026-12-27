from time import sleep

from client_consts import node_address, AUTOMATIC_PROCESSING_ENABLED
from current_pools import current_pools
from erg_pool.e_borrow_proxy import e_borrow_proxy_job
from erg_pool.e_interest_rate import e_update_interest_rate
from erg_pool.e_lend_proxy import e_lend_proxy_job
from erg_pool.e_liquidation import e_liquidation_job
from erg_pool.e_partial_repay_proxy import e_partial_repay_proxy_job
from erg_pool.e_repay_proxy import e_repay_proxy_job
from erg_pool.e_repay_to_pool import e_repay_to_pool_job
from erg_pool.e_withdraw_proxy import e_withdraw_proxy_job
from helpers.node_calls import unlock_wallet, current_height, generate_dummy_script
from logger import set_logger
from proposed_pools import pools as proposed_pools
from token_pools.auto_balance import auto_balance_job
from token_pools.repayments.automatic_repayment_spend_nft import automatic_repayment_job
from token_pools.repayments.t_repay_proxy_susd import t_repay_proxy_job
from token_pools.t_borrow_proxy_susd import t_borrow_proxy_job
from token_pools.t_interest_rate_susd import t_update_interest_rate
from token_pools.t_lend_proxy_sUsd import t_lend_proxy_job
from token_pools.t_partial_repay_proxy_susd import t_partial_repay_proxy_job
from token_pools.t_repay_to_pool_susd import t_repay_to_pool_job
from token_pools.t_withdraw_proxy_sigusd import t_withdraw_proxy_job

logger = set_logger(__name__)

# The newest pool in current_pools, plus any proposed pool that is not that same pool.
active_pools = current_pools[-1:]
active_nfts = {pool["POOL_NFT"] for pool in active_pools}
active_pools += [pool for pool in proposed_pools if pool["POOL_NFT"] not in active_nfts]

if __name__ == "__main__":
    logger.info("Beginning Off-Chain Bot")

    SLEEP_TIME = 5
    curr_height = -1
    unlock_wallet()
    dummy_script = generate_dummy_script(node_address)

    while not sleep(SLEEP_TIME):
        try:
            new_height = current_height()
            if new_height > curr_height:
                unlock_wallet()
                logger.debug("Block %d found", new_height)
                curr_height = new_height
                for pool in active_pools:
                    try:
                        if pool["is_Erg"]:
                            curr_tx_obj = e_lend_proxy_job(pool)
                            curr_tx_obj = e_withdraw_proxy_job(pool, curr_tx_obj)
                            curr_tx_obj = e_borrow_proxy_job(pool, curr_tx_obj)
                            curr_tx_obj = e_repay_to_pool_job(pool, curr_tx_obj)
                            e_repay_proxy_job(pool)
                            e_partial_repay_proxy_job(pool)
                            e_liquidation_job(pool, dummy_script, curr_height)
                            e_update_interest_rate(pool, curr_height, curr_tx_obj, dummy_script)
                        else:
                            curr_tx_obj = t_lend_proxy_job(pool)
                            curr_tx_obj = t_repay_to_pool_job(pool, curr_tx_obj)
                            curr_tx_obj = t_withdraw_proxy_job(pool, curr_tx_obj)
                            curr_tx_obj = t_borrow_proxy_job(pool, curr_tx_obj)
                            t_repay_proxy_job(pool)
                            t_partial_repay_proxy_job(pool)
                            if AUTOMATIC_PROCESSING_ENABLED:
                                automatic_repayment_job(pool)
                                auto_balance_job(pool)
                            t_update_interest_rate(pool, curr_height, curr_tx_obj, dummy_script)
                    except Exception:
                        logger.exception("Exception")
        except KeyboardInterrupt:
            raise
        except Exception:
            logger.exception("Exception")
            curr_height -= 1