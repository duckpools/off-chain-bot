"""
Indexer: reads the pools from the chain and keeps the database behind the API up to date.

Runs until it is stopped with Ctrl+C or SIGTERM. Needs DATABASE_URL. See docs/indexer.md.
"""
import os

# client_consts asks for these on import. The indexer only reads public data, so it does not need real ones.
os.environ.setdefault("API_KEY", "")
os.environ.setdefault("WALLET_PASS", "")

from database_services.db_routine import db_routine

if __name__ == "__main__":
    db_routine(parallel_sync=True)
