// Baseline: each v2 contract template listed below, rendered with the deployed constants, compiles to exactly
// the ErgoTree of the address configured in proposed_pools.py (QUACKS v2 pool). If a change to a template
// changes its bytes, the matching test fails: that is the signal that the change needs a new address/redeploy.
//
// Each template is keyed to the hashes of the *deployed* trees it depends on (e.g. the pool to blake2b256 of
// the deployed collateral tree), so one changed template fails only its own test (as long as it still compiles).
// For auto-balance, only the Python block of contracts/autobalance_script.md is checked, not the separate listing.
// Not covered: contracts without a Python generator (contracts/closure.md, contracts/v1_*.md, the lend, withdraw,
// repay and partial-repay proxies) and generate_logic_script_simple (no configured address).
import { test } from "node:test";
import assert from "node:assert/strict";
import { render, deployedPool, compileTree, treeOf, blakeHex, b58, assertSameTree } from "./lib.mjs";

const pool = deployedPool();
const hashOf = (address) => b58(blakeHex(treeOf(address)));
const quoteScript = (quoteNFT) => pool.quotes.find((q) => q.quoteNFT === quoteNFT).quoteScript;

// [name, deployed address, ErgoTree version, generator, ...generator arguments]
const CASES = [
  ["pool", pool.pool, 0, "generate_pool_script",
    hashOf(pool.collateral), b58(pool.INTEREST_NFT), b58(pool.PARAMETER_NFT)],
  ["collateral", pool.collateral, 0, "generate_collateral_script",
    hashOf(pool.repayment), b58(pool.INTEREST_NFT), b58(pool.CURRENCY_ID)],
  ["repayment", pool.repayment, 0, "generate_repayment_script", b58(pool.POOL_NFT)],
  ["interest", pool.interest, 0, "generate_interest_script", b58(pool.POOL_NFT), b58(pool.INTEREST_PARAMETER_NFT)],
  // four Logic NFTs share the standard quote script; 0058191a uses the LP variant
  ["quote (logic, standard)", quoteScript("1c72a845195aea10ae9ac073cec4a83fb9c246746e7ee14d008c32bc9d2a0e59"), 0,
    "generate_logic_script"],
  ["quote (logic, LP)", quoteScript("0058191ab05515f26085a01016afb6cd0febfef4cf6135ea6b8a76ce33856608"), 0,
    "generate_logic_script_lp"],
  ["proxy_borrow", pool.proxy_borrow, 0, "generate_proxy_borrow_script",
    hashOf(pool.collateral), b58(pool.POOL_NFT), b58(pool.BORROW_TOKEN), b58(pool.CURRENCY_ID)],
  ["auto_balance (contracts/autobalance_script.md)", pool.auto_balance_address, 1, "generate_autobalance_script",
    hashOf(pool.collateral)],
];

for (const [name, address, version, generator, ...args] of CASES) {
  test(`${name}: repo template compiles to the deployed tree`, (t) => {
    const tree = compileTree(render(generator, ...args), version);
    t.diagnostic(`${tree.length / 2} bytes, blake2b256 ${blakeHex(tree).slice(0, 16)}...`);
    assertSameTree(tree, treeOf(address), name);
  });
}

// Guard against a vacuous baseline: a template rendered with a wrong constant must not match.
test("baseline detects a changed template (collateral keyed to the wrong interest NFT)", () => {
  const tree = compileTree(render("generate_collateral_script",
    hashOf(pool.repayment), b58(pool.POOL_NFT), b58(pool.CURRENCY_ID)));
  assert.throws(() => assertSameTree(tree, treeOf(pool.collateral)), /differs from the deployed tree/);
});
