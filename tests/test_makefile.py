import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def dry(*args, **env):
    """展開 make 指令但不執行，且不讀使用者真實的 .env。"""
    return subprocess.run(
        ["make", "-n", "ENV_FILE=/dev/null", *args],
        capture_output=True, text=True, cwd=ROOT,
        env={"PATH": os.environ["PATH"], **env},
    )


def test_local_targets_kind_context():
    assert "--kube-context kind-llm-local" in dry("up", "ENV=local").stdout


def test_dev_targets_gke_context():
    out = dry("up", "ENV=dev", GCP_PROJECT="p", GCP_ZONE="asia-east1-a", GPU_NODE_HOURLY_USD="1").stdout
    assert "--kube-context gke_p_asia-east1-a_llm-dev" in out


def test_dev_requires_project():
    r = dry("up", "ENV=dev")
    assert r.returncode != 0 and "GCP_PROJECT" in r.stderr


def test_kubeconfig_is_repo_local():
    r = subprocess.run(
        ["make", "-s", "ENV_FILE=/dev/null", "print-kubeconfig"],
        capture_output=True, text=True, cwd=ROOT,
        env={"PATH": os.environ["PATH"], "KUBECONFIG": "/somewhere/else"},
    )
    assert r.stdout.strip() == str(ROOT / ".kube" / "config")
