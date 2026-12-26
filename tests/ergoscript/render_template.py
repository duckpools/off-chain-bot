"""Render a v2 contract template to ErgoScript source, offline. Used by the node tests in this folder.

    python render_template.py <generator> [args...]   ->  ErgoScript source on stdout
    python render_template.py --deployed              ->  proposed_pools.pools[0] as JSON on stdout

The generators in contracts/quacks.py end with `return compile_script(source)`, and compile_script asks the
node's /script/p2sAddress endpoint. Here compile_script is replaced by a stub that returns the source unchanged,
so the repo's own generator code renders the template and nothing contacts a node. The tests then compile the
source with Fleet.

generate_autobalance_script is not in quacks.py; it exists only as a Python block in
contracts/autobalance_script.md, so that block is executed with the same stub.
"""
import json
import os
import re
import sys
import types

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def compile_script_stub(source):
    return source


def install_offline_stub():
    """Replace helpers.node_calls with a stub whose compile_script returns the source.

    Only called from main(), never at import time: if something else (e.g. pytest) imports this module, its real
    helpers.node_calls must stay untouched. Must run before contracts.quacks is imported (it does
    `from helpers.node_calls import compile_script`).
    """
    sys.dont_write_bytecode = True  # do not leave __pycache__ folders in the repo when the tests run
    sys.path.insert(0, REPO)
    stub = types.ModuleType("helpers.node_calls")
    stub.compile_script = compile_script_stub
    sys.modules["helpers.node_calls"] = stub


def read(path):
    with open(os.path.join(REPO, path), encoding="utf-8") as f:
        return f.read()


def md_block(path, lang):
    """First ```<lang> code block of a contracts/*.md file."""
    match = re.search(r"```" + lang + r"\s*\n(.*?)```", read(path), re.S)
    if not match:
        raise SystemExit(f"no ```{lang} block in {path}")
    return match.group(1)


def autobalance_generator():
    namespace = {"compile_script": compile_script_stub}
    exec(md_block("contracts/autobalance_script.md", "python"), namespace)
    return namespace["generate_autobalance_script"]


def generator(name):
    if name == "generate_autobalance_script":
        return autobalance_generator()
    import contracts.quacks as quacks
    if not name.startswith("generate_") or not hasattr(quacks, name):
        raise SystemExit(f"unknown generator {name}")
    return getattr(quacks, name)


def main(argv):
    install_offline_stub()
    if argv[:1] == ["--deployed"]:
        import proposed_pools
        print(json.dumps(proposed_pools.pools[0]))
        return
    if not argv:
        raise SystemExit(__doc__)
    # bytes, so the Windows console code page cannot change the source
    sys.stdout.buffer.write(generator(argv[0])(*argv[1:]).encode("utf-8"))


if __name__ == "__main__":
    main(sys.argv[1:])
