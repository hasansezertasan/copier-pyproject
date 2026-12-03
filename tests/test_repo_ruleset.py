"""``include_repo_ruleset`` renders the repository ruleset + sync workflow.

Guards the branch-protection-as-code design (context/repo-setup.md): the
ruleset JSON and its idempotent sync workflow render only when the toggle is
on, the JSON is valid and encodes the fixed review/bypass/merge policy, and the
required-status-check contexts match the check names this template ships (with
the Trivy context gated on ``include_web``). All are job names; the task-list
gate keys on the ``Check PR task list`` job itself, whose enforce step fails
the job when the action reports unticked boxes — a required check on the
action's synthetic check run stopped being honored by ruleset evaluation
(upstream issue #418), so bot PRs stay green through the job conclusion.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import yaml


def _ruleset(root: Path) -> Path:
    return root / ".github" / "rulesets" / "main.json"


def _workflow(root: Path) -> Path:
    return root / ".github" / "workflows" / "ruleset-sync.yml"


def _load(root: Path) -> dict[str, Any]:
    return json.loads(_ruleset(root).read_text(encoding="utf-8"))


def _rule(ruleset: dict[str, Any], rule_type: str) -> dict[str, Any]:
    for rule in ruleset["rules"]:
        if rule["type"] == rule_type:
            return rule
    raise AssertionError(f"no {rule_type} rule in ruleset")


def _status_contexts(ruleset: dict[str, Any]) -> list[str]:
    params = _rule(ruleset, "required_status_checks")["parameters"]
    return [c["context"] for c in params["required_status_checks"]]


def test_ruleset_absent_by_default(render: Callable[..., Path]) -> None:
    root = render()  # library preset → toggle off
    assert not _ruleset(root).exists()


def test_ruleset_absent_when_off(render: Callable[..., Path]) -> None:
    assert not _ruleset(render(include_repo_ruleset=False)).exists()


def test_ruleset_present_under_full_preset(render: Callable[..., Path]) -> None:
    assert _ruleset(render(preset="full")).exists()


def test_ruleset_renders_valid_policy(render: Callable[..., Path]) -> None:
    ruleset = _load(render(include_repo_ruleset=True))  # json.loads asserts valid JSON
    assert ruleset["name"] == "Protect main"
    assert ruleset["enforcement"] == "active"
    assert ruleset["bypass_actors"] == []
    assert ruleset["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    pr = _rule(ruleset, "pull_request")["parameters"]
    assert pr["required_approving_review_count"] == 0
    assert pr["allowed_merge_methods"] == ["squash"]
    rule_types = {r["type"] for r in ruleset["rules"]}
    assert {"deletion", "non_fast_forward", "required_linear_history"} <= rule_types


def test_ruleset_status_contexts_non_web(render: Callable[..., Path]) -> None:
    ruleset = _load(render(include_repo_ruleset=True, include_web=False))
    assert _status_contexts(ruleset) == [
        "check",
        "Validate branch name",
        "Validate PR title",
        "Verify linked issue",
        "Check PR task list",
        "Dependency audit (pip-audit)",
        "Secret scan (gitleaks)",
    ]


def test_ruleset_status_contexts_web_adds_trivy(render: Callable[..., Path]) -> None:
    ruleset = _load(
        render(include_repo_ruleset=True, include_web=True, web_framework="fastapi")
    )
    contexts = _status_contexts(ruleset)
    assert contexts[-1] == "Container image scan (Trivy)"
    assert contexts.count("Container image scan (Trivy)") == 1


def test_sync_workflow_absent_by_default(render: Callable[..., Path]) -> None:
    assert not _workflow(render()).exists()


def test_sync_workflow_present_when_enabled(render: Callable[..., Path]) -> None:
    root = render(include_repo_ruleset=True)
    text = _workflow(root).read_text(encoding="utf-8")
    # Raw-wrapped GitHub Actions syntax must survive rendering verbatim
    # (``${{ ... }}`` legitimately contains ``{{``, so only block tags and the
    # raw wrapper itself are checked for leftover Jinja).
    assert "${{ secrets.REPO_ADMIN_TOKEN }}" in text
    assert "${{ github.repository }}" in text
    assert "{%" not in text
    assert "raw" not in text.split("run:", 1)[0]  # no leftover {%- raw -%} wrapper
    # Hardening markers.
    assert "persist-credentials: false" in text
    assert "permissions: {}" in text


def _setup_doc(root: Path) -> str:
    # Maintainer branch-protection setup lives in REPOSITORY_SETUP.rst
    # (not the contributor-facing CONTRIBUTING.md); see context/repo-setup.md.
    return (root / "REPOSITORY_SETUP.rst").read_text(encoding="utf-8")


def test_sync_workflow_pat_is_behind_a_reviewed_environment(
    render: Callable[..., Path],
) -> None:
    """The admin PAT is an environment secret, so a workflow edit can't reach it."""
    root = render(include_repo_ruleset=True)
    workflow = yaml.safe_load(_workflow(root).read_text(encoding="utf-8"))
    assert workflow["jobs"]["sync"]["environment"] == "ruleset-admin"
    assert "--env ruleset-admin" in _setup_doc(root)


def test_setup_doc_checks_the_pat_gate_not_just_the_ruleset(
    render: Callable[..., Path],
) -> None:
    """A green sync run cannot prove the PAT is gated, so the guide checks it.

    GitHub creates a referenced environment with no protection on first use, and
    a repository secret stays readable inside it. Projects set up before v1.13.0
    stored the token that way and the ruleset check alone stayed green.
    """
    text = _setup_doc(render(include_repo_ruleset=True))
    # Secrets are looked up by name (no 30-per-page listing to miss), after a
    # listing proves admin access so a 404 really means "absent".
    assert '[ "$(status "repos/$repo/actions/secrets")" = 200 ]' in text
    assert '"$(status "repos/$repo/actions/secrets/REPO_ADMIN_TOKEN")" = 404' in text
    assert "repos/$repo/environments/ruleset-admin/secrets/REPO_ADMIN_TOKEN" in text
    # An organization secret shared with the repository is rejected too.
    assert 'gh api --paginate "repos/$repo/actions/organization-secrets"' in text
    # Only 404 counts as absent; any other lookup failure fails the check.
    assert "*) false ;;" in text
    # ... and absent is fine only where the guide says to skip the PAT.
    assert '404) gh api "repos/$repo" --jq .private | grep -qx true ;;' in text
    # An environment that holds the token must be reviewed and branch-limited.
    assert 'any(.protection_rules[]; .type == "required_reviewers")' in text
    assert ".deployment_branch_policy.custom_branch_policies == true" in text
    # ... whose only allowed ref is the default branch, not `*` or another one.
    assert "environments/ruleset-admin/deployment-branch-policies" in text
    assert '== [\\"branch:$default\\"]' in text


def test_setup_doc_documents_pat_when_enabled(render: Callable[..., Path]) -> None:
    text = _setup_doc(render(include_repo_ruleset=True))
    assert "REPO_ADMIN_TOKEN" in text
    assert "ruleset-sync.yml" in text


def test_setup_doc_manual_protection_when_disabled(
    render: Callable[..., Path],
) -> None:
    text = _setup_doc(render(include_repo_ruleset=False))
    # Falls back to the manual branch-protection instructions.
    assert "branches/main/protection" in text
    assert "REPO_ADMIN_TOKEN" not in text
