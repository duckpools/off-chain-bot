# Indexer

`indexer.py` reads the pools from the chain and writes them to the Postgres database that the API reads. It is
separate from the bot (`main.py`): it signs nothing, needs no wallet, and either one can restart without the other.

## Run it

It needs Python 3.10 or newer with `requests` and `psycopg2-binary`, and these settings in the environment:

    DATABASE_URL=postgresql://user:password@host:port/database?sslmode=require
    NODE_URL=http://host:9053

`NODE_URL` only counts if `client_consts.py` reads it. Any synced Ergo node will do.

Give it its own clone of the repository. The bot and the indexer both write `main.log` and both write it in the
folder they are started from.

    python indexer.py

It runs until it is stopped. Ctrl+C or SIGTERM lets it finish the step it is in, which can take some minutes. When
the node, the explorer or the database does not answer, it gives up on that loop, waits a minute and tries again.

## Run it as a service

`/etc/systemd/system/duckpools-indexer.service`, with your own user and paths:

    [Unit]
    Description=duckpools indexer
    After=network-online.target
    Wants=network-online.target
    StartLimitIntervalSec=0

    [Service]
    User=duckpools
    WorkingDirectory=/opt/duckpools-indexer
    EnvironmentFile=/etc/duckpools-indexer.env
    ExecStart=/opt/duckpools-indexer/venv/bin/python -u indexer.py
    Restart=always
    RestartSec=30
    TimeoutStopSec=900

    [Install]
    WantedBy=multi-user.target

`/etc/duckpools-indexer.env` holds the two settings above and should be readable by root only
(`chmod 600`). Then:

    sudo systemctl daemon-reload
    sudo systemctl enable --now duckpools-indexer
    journalctl -u duckpools-indexer -f

## Rebuild the database from the chain

Build into a new database, so the API keeps answering from the old one until the new one is ready.

1. Create an empty database and its tables:

       createdb -h HOST -p PORT -U USER duckpools_new
       psql "NEW_DATABASE_URL" -f database/schema.sql

2. Copy the two tables that cannot be read back from the chain, USD rates and headline stats:

       psql "OLD_DATABASE_URL" -c "\copy (SELECT pooled_asset, usd_rate, timestamp FROM currency_rates) TO 'rates.csv' CSV"
       psql "NEW_DATABASE_URL" -c "\copy currency_rates (pooled_asset, usd_rate, timestamp) FROM 'rates.csv' CSV"
       psql "OLD_DATABASE_URL" -c "\copy (SELECT all_time_volume_by_asset, total_value_locked, quacks_holders, timestamp FROM headlinestats) TO 'stats.csv' CSV"
       psql "NEW_DATABASE_URL" -c "\copy headlinestats (all_time_volume_by_asset, total_value_locked, quacks_holders, timestamp) FROM 'stats.csv' CSV"

3. Point `DATABASE_URL` of the indexer at the new database and restart it. The first loop reads the whole history.
   It fetches every transaction separately, so it takes a while. Let it finish: if it is stopped, it starts again from
   the beginning. Later loops only read what is new.

4. The first loop is done when this returns a height above 0:

       psql "NEW_DATABASE_URL" -c "SELECT block_height, created_at FROM sync_checkpoints WHERE checkpoint_type = 'ingested' AND pool_nft IS NULL"

5. Point `DATABASE_URL` of the API at the new database and restart the API. Keep the old database until you have
   checked the site.

## When the data stops moving

The `ingested` checkpoint from step 4 is where the last finished sync ended. A sync that could not read or store
everything does not move it, and the next one reads the same blocks again. If it stays behind, look for `FAILED` in
`main.log`: the line names the pool and the reason.
