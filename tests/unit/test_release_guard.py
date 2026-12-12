import base64
import hashlib

from pulse.api import page_policy
from scripts.release_guard import eligible


def test_release_protection():
    rule = {"type": "required_reviewers", "prevent_self_review": True, "reviewers": [{"id": 1}]}
    env = {
        "name": "production",
        "deployment_branch_policy": {"protected_branches": True},
        "protection_rules": [rule],
    }
    main = "refs/heads/main"
    assert eligible(main, "true", env)
    assert not eligible(main, "false", env)
    assert not eligible("refs/heads/test", "true", env)
    assert not eligible(main, "true", {})
    assert not eligible(main, "true", {**env, "deployment_branch_policy": None})
    for changes in ({"prevent_self_review": False}, {"reviewers": []}, {"type": "wait_timer"}):
        assert not eligible(main, "true", {**env, "protection_rules": [{**rule, **changes}]})


def test_dashboard_policy():
    html = b"<style>body{}</style><script>first\r\nsecond</script>"
    expected = base64.b64encode(hashlib.sha256(b"first\nsecond").digest()).decode()
    policy = page_policy(html)
    assert f"script-src 'sha256-{expected}'" in policy
    assert "unsafe-inline" not in policy
    assert "script-src 'none'" in page_policy(html + html)
