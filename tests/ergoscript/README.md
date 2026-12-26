# Contract tests (ErgoScript)

These tests compile eight v2 contract templates offline with the Fleet SDK (no node, explorer or keys) and check
that each one still produces the exact ErgoTree of the deployed address in `proposed_pools.py`. If a template
change makes one of them fail, that change means a new contract address and a redeploy.

You need Node.js 20 or newer and Python 3.

```bash
cd tests/ergoscript
npm ci        # installs the pinned Fleet SDK versions into tests/ergoscript/node_modules
npm test      # runs node --test
```

- `deployed.test.mjs` is the comparison with the deployed contracts.
- `mockchain-smoke.test.mjs` is a minimal mock-chain spend to copy when writing contract tests.
- `render_template.py` renders the templates with the repo's own Python generators. It replaces the node call in
  `compile_script` with a stub.

If `python` is not on your PATH, set `DUCKPOOLS_PYTHON` to a Python 3 executable.

Not covered: contracts without a Python generator (`contracts/closure.md`, `contracts/v1_*.md`, and the lend,
withdraw, repay and partial-repay proxies) and `generate_logic_script_simple`, which has no address in
`proposed_pools.py`. For auto-balance, only the Python block in `contracts/autobalance_script.md` is checked, not the
separate ErgoScript listing in that file.
