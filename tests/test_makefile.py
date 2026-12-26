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


def test_dev_targets_eks_context():
    out = dry("up", "ENV=dev", AWS_ACCOUNT_ID="123456789012", AWS_ZONE="us-west-2d", GPU_NODE_HOURLY_USD="1").stdout
    assert "--kube-context arn:aws:eks:us-west-2:123456789012:cluster/llm-dev" in out


def test_dev_requires_account():
    r = dry("up", "ENV=dev")
    assert r.returncode != 0 and "AWS_ACCOUNT_ID" in r.stderr


def test_kubeconfig_is_repo_local():
    r = subprocess.run(
        ["make", "-s", "ENV_FILE=/dev/null", "print-kubeconfig"],
        capture_output=True, text=True, cwd=ROOT,
        env={"PATH": os.environ["PATH"], "KUBECONFIG": "/somewhere/else"},
    )
    assert r.stdout.strip() == str(ROOT / ".kube" / "config")


DEV = dict(AWS_ACCOUNT_ID="123456789012", AWS_ZONE="us-west-2d", GPU_NODE_HOURLY_USD="1")


def test_infra_targets_only_touch_dev():
    for target in ("infra-plan", "infra-apply", "infra-destroy"):
        out = dry(target, "ENV=dev", **DEV).stdout
        assert "infra/live/dev" in out and "prod" not in out


def test_infra_refuses_local():
    r = dry("infra-apply", "ENV=local")
    assert r.returncode != 0 and "ENV=dev" in r.stderr


def test_dev_up_order():
    out = dry("up", "ENV=dev", **DEV).stdout
    # 前置檢查必須在開始計費之前
    assert out.index("preflight.sh") < out.index("-- apply") < out.index("update-kubeconfig") < out.index("helmfile")


def test_dev_down_order():
    out = dry("down", "ENV=dev", **DEV).stdout
    assert out.index("helmfile") < out.index("-- destroy") < out.index("check-leftovers.sh")
    assert "kind delete" not in out


def test_local_up_does_not_touch_cloud():
    out = dry("up", "ENV=local").stdout
    assert "terragrunt" not in out and "aws eks" not in out


def test_rejects_unknown_gpu_driver_mode():
    r = dry("up", "ENV=dev", "GPU_DRIVER=oprator", **DEV)
    assert r.returncode != 0 and "GPU_DRIVER" in r.stderr


def test_two_models_need_two_gpu_nodes():
    r = dry("up", "ENV=dev", "MODELS=2", "GPU_MAX_NODES=1", **DEV)
    assert r.returncode != 0 and "GPU_MAX_NODES=2" in r.stderr
    assert dry("up", "ENV=dev", "GPU_MAX_NODES=1", **DEV).returncode == 0
