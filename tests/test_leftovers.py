import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# 依查詢的資源種類回傳 $VMS、$DISKS、$CLUSTERS；FAIL=1 時模擬查詢失敗
GCLOUD = """#!/bin/sh
[ -n "$FAIL" ] && { echo "permission denied" >&2; exit 1; }
case "$*" in
  *"instances list"*) printf '%s' "$VMS" ;;
  *"disks list"*) printf '%s' "$DISKS" ;;
  *"clusters list"*) printf '%s' "$CLUSTERS" ;;
esac
"""


@pytest.fixture
def check(tmp_path):
    stub = tmp_path / "gcloud"
    stub.write_text(GCLOUD)
    stub.chmod(0o755)

    def call(**env):
        return subprocess.run(
            ["scripts/check-leftovers.sh"], capture_output=True, text=True, cwd=ROOT,
            env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "GCP_PROJECT": "p", **env})
    return call


def test_clean_project_passes(check):
    assert check().returncode == 0


@pytest.mark.parametrize("kind", ["VMS", "DISKS", "CLUSTERS"])
def test_any_leftover_fails_and_is_listed(check, kind):
    r = check(**{kind: "left-behind"})
    assert r.returncode != 0 and "left-behind" in r.stdout + r.stderr


def test_failed_query_is_not_reported_as_clean(check):
    assert check(FAIL="1").returncode != 0
