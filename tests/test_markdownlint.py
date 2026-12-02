"""The generated markdownlint config keeps table-destroying autofixes off.

``.config/.markdownlint-cli2.jsonc`` ships ``fix: true``, so every enabled rule's
autofix rewrites files in place on each commit. MD060/table-column-style pads
the pipes of a table's delimiter row; when that row is compact and lacks a
leading pipe (``-|:-:|---``), the padded result (``- | :-: | ---``) parses as a
bullet list item and the table silently degrades to paragraph text (issue #276).

The assertions cover the wiring as well as the value, since a rule file the
CLI never loads would disable nothing: the ``extends`` chain from the config
the prek hook passes via ``--config`` must actually reach the file carrying the
disable. markdownlint-cli2 resolves ``extends`` relative to the config file's
own directory, so the check resolves it the same way.
Whether markdownlint then honors ``MD060: false`` is upstream's contract — the
harness renders and inspects, it does not install the generated project's node
toolchain (context/template-testing.md).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

import yaml

RULES = ".github/linters/.markdownlint.yml"
CLI2 = ".config/.markdownlint-cli2.jsonc"
# The MegaLinter entry point, which reaches the same rules via its own relative
# extends (template/.github/linters/.markdownlint-cli2.yaml).
LINTERS_CLI2 = ".github/linters/.markdownlint-cli2.yaml"


def test_table_column_style_autofix_is_disabled(render: Callable[..., Path]) -> None:
    root = render()

    # The premise: autofix is on, so an unsafe fixer corrupts files silently.
    cli2_path = root / CLI2
    cli2 = cli2_path.read_text(encoding="utf-8")
    assert '"fix": true' in cli2
    # ... and the rule file below is the one that run actually loads.
    extends = re.search(r'"extends": "([^"]+)"', cli2)
    assert extends is not None
    rules_path = root / RULES
    assert (cli2_path.parent / extends.group(1)).resolve() == rules_path.resolve()

    # The config is outside markdownlint-cli2's discovery path, so the hook must
    # pass it explicitly or the run falls back to default rules.
    prek = (root / "prek.toml").read_text(encoding="utf-8")
    assert f'args = ["--config", "{CLI2}"]' in prek

    rules = yaml.safe_load(rules_path.read_text(encoding="utf-8"))
    assert rules["MD060"] is False

    # MegaLinter's entry point extends the same file by a relative path.
    linters_cli2 = yaml.safe_load((root / LINTERS_CLI2).read_text(encoding="utf-8"))
    assert (
        rules_path.parent / linters_cli2["config"]["extends"]
    ).resolve() == rules_path.resolve()
