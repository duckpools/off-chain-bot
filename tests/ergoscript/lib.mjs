// Shared helpers for the offline contract tests. Nothing here contacts a node or an explorer.
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { compile } from "@fleet-sdk/compiler";
import { ErgoAddress } from "@fleet-sdk/core";
import { base58, blake2b256, hex } from "@fleet-sdk/crypto";

const RENDER = fileURLToPath(new URL("./render_template.py", import.meta.url));
// Any Python 3 works (the renderer only needs the standard library). Set DUCKPOOLS_PYTHON if `python` is not on PATH.
const PYTHON = process.env.DUCKPOOLS_PYTHON || "python";

function renderTemplatePy(...args) {
  try {
    return execFileSync(PYTHON, [RENDER, ...args], { encoding: "utf8" });
  } catch (e) {
    const hint = "set DUCKPOOLS_PYTHON to a Python 3 executable";
    if (e.code === "ENOENT") throw new Error(`cannot run "${PYTHON}": ${hint}`);
    // A non-zero exit: a renderer error, or on Windows the Microsoft Store "python" alias, which exists but only
    // prints "Python was not found". Show the child's stderr, not the raw execFileSync error object.
    if (e.status) throw new Error(`"${PYTHON} render_template.py ${args.join(" ")}" failed (exit ${e.status}): ` +
      `${String(e.stderr || "").trim()}\n(if this is not a Python 3, ${hint})`);
    throw e;
  }
}

/** ErgoScript source from the repo's own Python generator (see render_template.py). */
export const render = (generator, ...args) => renderTemplatePy(generator, ...args);

/** The deployed QUACKS v2 pool entry of proposed_pools.py (addresses and token ids). */
export const deployedPool = () => JSON.parse(renderTemplatePy("--deployed"));

/**
 * Compile the way the deployed trees were built: segregated constants; ErgoTree version 0 for the quacks.py
 * contracts, version 1 for autobalance (its deployed tree has header 0x19).
 */
export const compileTree = (source, version = 0) => compile(source, { version, segregateConstants: true }).toHex();

export const treeOf = (address) => ErgoAddress.decode(address).ergoTree;
export const blakeHex = (treeHex) => hex.encode(blake2b256(hex.decode(treeHex)));
/** Templates take hashes and token ids as fromBase58("..."); the configs hold them as hex. */
export const b58 = (hexString) => base58.encode(hex.decode(hexString));

/** Byte equality of two ErgoTrees, with a short failure message (size, hash, first differing byte). */
export function assertSameTree(actual, expected, label = "tree") {
  if (actual === expected) return;
  let i = 0;
  while (i < actual.length && actual[i] === expected[i]) i++;
  throw new Error(`${label} differs from the deployed tree: ${actual.length / 2} B (blake ${blakeHex(actual).slice(0, 16)}) vs ` +
    `deployed ${expected.length / 2} B (blake ${blakeHex(expected).slice(0, 16)}), first difference at byte ${Math.floor(i / 2)}`);
}
