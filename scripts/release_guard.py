"""Fail closed before requesting deployment credentials."""

import json
import os
import sys


def eligible(ref, protected, environment):
    policy = environment.get("deployment_branch_policy") or {}
    return (
        ref == "refs/heads/main"
        and protected == "true"
        and environment.get("name") == "production"
        and policy.get("protected_branches") is True
        and any(
            rule.get("type") == "required_reviewers"
            and rule.get("prevent_self_review") is True
            and bool(rule.get("reviewers"))
            for rule in environment.get("protection_rules", [])
        )
    )


if __name__ == "__main__":
    if not eligible(
        os.getenv("GITHUB_REF"), os.getenv("GITHUB_REF_PROTECTED"), json.load(sys.stdin)
    ):
        raise SystemExit(
            "Release blocked. Verify protected main, protected branches only and independent production reviewers."
        )
