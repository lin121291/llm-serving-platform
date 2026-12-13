import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ["gcloud", "gke-gcloud-auth-plugin", "terraform", "terragrunt", "helm", "helmfile", "kubectl", "jq"]


@pytest.fixture
def preflight(tmp_path):
    """只有指定的工具存在；gcloud 的登入狀態由 LOGGED_IN 控制。"""
    def call(missing=(), logged_in=True):
        for tool in TOOLS:
            if tool in missing:
                continue
            f = tmp_path / tool
            f.write_text(f"#!/bin/sh\nexit {0 if logged_in else 1}\n" if tool == "gcloud" else "#!/bin/sh\n")
            f.chmod(0o755)
        return subprocess.run(["/bin/bash", "scripts/preflight.sh"], capture_output=True, text=True,
                              cwd=ROOT, env={"PATH": str(tmp_path)})
    return call


def test_passes_when_everything_is_ready(preflight):
    r = preflight()
    assert r.returncode == 0, r.stderr


def test_names_every_missing_tool(preflight):
    r = preflight(missing=["gke-gcloud-auth-plugin", "jq"])
    assert r.returncode != 0
    assert "gke-gcloud-auth-plugin" in r.stderr and "jq" in r.stderr


def test_fails_when_credentials_do_not_work(preflight):
    r = preflight(logged_in=False)
    assert r.returncode != 0 and "gcloud auth" in r.stderr
