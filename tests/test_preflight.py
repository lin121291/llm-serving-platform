import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ["aws", "terraform", "terragrunt", "helm", "helmfile", "kubectl", "jq"]

AWS = """#!/bin/sh
[ -n "$LOGGED_OUT" ] && exit 1
case "$*" in
  *get-caller-identity*) echo 123456789012 ;;
  *get-service-quota*) [ -n "$QUOTA" ] || exit 1; echo "$QUOTA" ;;
esac
"""


@pytest.fixture
def preflight(tmp_path):
    """只有指定的工具存在；aws 的登入狀態與配額由環境變數控制。"""
    def call(missing=(), **env):
        for tool in TOOLS:
            if tool in missing:
                continue
            f = tmp_path / tool
            f.write_text(AWS if tool == "aws" else "#!/bin/sh\n")
            f.chmod(0o755)
        return subprocess.run(
            ["/bin/bash", "scripts/preflight.sh"], capture_output=True, text=True, cwd=ROOT,
            env={"PATH": str(tmp_path), "AWS_ACCOUNT_ID": "123456789012", "AWS_REGION": "us-west-2",
                 "QUOTA": "8.0", **env})
    return call


def test_passes_when_everything_is_ready(preflight):
    r = preflight()
    assert r.returncode == 0, r.stderr


def test_names_every_missing_tool(preflight):
    r = preflight(missing=["aws", "jq"])
    assert r.returncode != 0
    assert "aws" in r.stderr and "jq" in r.stderr


def test_fails_when_credentials_do_not_work(preflight):
    r = preflight(LOGGED_OUT="1")
    assert r.returncode != 0 and "aws configure" in r.stderr


def test_fails_when_logged_in_to_another_account(preflight):
    r = preflight(AWS_ACCOUNT_ID="999999999999")
    assert r.returncode != 0 and "123456789012" in r.stderr


def test_requires_account_to_be_declared(preflight):
    r = preflight(AWS_ACCOUNT_ID="")
    assert r.returncode != 0 and "AWS_ACCOUNT_ID" in r.stderr


@pytest.mark.parametrize("quota", ["0.0", "4.0", ""])
def test_fails_when_gpu_quota_is_insufficient_or_unknown(preflight, quota):
    r = preflight(QUOTA=quota)
    assert r.returncode != 0 and "配額" in r.stderr


def test_single_gpu_node_needs_half_the_quota(preflight):
    assert preflight(QUOTA="6.0", GPU_MAX_NODES="1").returncode == 0
    assert preflight(QUOTA="6.0", GPU_MAX_NODES="2").returncode != 0
