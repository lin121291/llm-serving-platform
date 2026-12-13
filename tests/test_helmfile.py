import os
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def releases(env, **extra):
    out = subprocess.run(
        ["helmfile", "-f", "deploy/helmfile.yaml.gotmpl", "-e", env, "list", "--output", "json"],
        capture_output=True, text=True, cwd=ROOT, env={**os.environ, **extra}, check=True).stdout
    return {r["name"] for r in yaml.safe_load(out) if r["enabled"]}


def test_dcgm_exporter_only_runs_where_gpus_exist():
    common = {"kps", "keda", "vllm", "observability"}
    assert releases("local") == common
    assert releases("dev", GPU_NODE_HOURLY_USD="1") == common | {"dcgm-exporter"}


def test_second_model_is_opt_in():
    assert "vllm-small" not in releases("local")
    assert "vllm-small" in releases("local", MODELS="2")


def rendered_max_replicas(env, **extra):
    out = subprocess.run(
        ["helmfile", "-f", "deploy/helmfile.yaml.gotmpl", "-e", env, "-l", "name=vllm", "template", "--skip-deps", "--skip-needs"],
        capture_output=True, text=True, cwd=ROOT, env={**os.environ, **extra}, check=True).stdout
    [so] = [d for d in yaml.safe_load_all(out) if d and d["kind"] == "ScaledObject"]
    return so["spec"]["maxReplicaCount"]


def test_two_models_fit_in_two_gpus():
    # 第二個模型佔用一張 GPU，第一個模型就不能再擴到 2，否則會一直有 Pending pod
    assert rendered_max_replicas("dev", GPU_NODE_HOURLY_USD="1") == 2
    assert rendered_max_replicas("dev", GPU_NODE_HOURLY_USD="1", MODELS="2") == 1


OPERATOR = {"GPU_NODE_HOURLY_USD": "1", "GPU_DRIVER": "operator"}


def test_operator_replaces_standalone_dcgm_exporter():
    # GPU Operator 內建 dcgm-exporter，兩個一起裝會重複計算 GPU 指標
    names = releases("dev", **OPERATOR)
    assert {"gpu-operator", "gpu-operator-quota"} <= names and "dcgm-exporter" not in names
    assert "gpu-operator" not in releases("dev", GPU_NODE_HOURLY_USD="1")
    assert "gpu-operator" not in releases("local", GPU_DRIVER="operator")


def cluster_policy(**extra):
    out = subprocess.run(
        ["helmfile", "-f", "deploy/helmfile.yaml.gotmpl", "-e", "dev", "-l", "name=gpu-operator", "template", "--skip-needs"],
        capture_output=True, text=True, cwd=ROOT, env={**os.environ, **OPERATOR, **extra}, check=True).stdout
    [policy] = [d for d in yaml.safe_load_all(out) if d and d["kind"] == "ClusterPolicy"]
    return policy["spec"]


def test_driver_version_is_declared_and_upgradable():
    assert cluster_policy()["driver"]["version"] == "580.196.11"
    spec = cluster_policy(GPU_DRIVER_VERSION="595.91.07")
    assert spec["driver"]["enabled"] is True and spec["driver"]["version"] == "595.91.07"
    upgrade = spec["driver"]["upgradePolicy"]
    assert upgrade["autoUpgrade"] is True and upgrade["maxParallelUpgrades"] == 1
    # vLLM 的 /dev/shm 是 emptyDir，不允許刪除的話升級會卡住
    assert upgrade["podDeletion"]["deleteEmptyDir"] is True
    assert spec["dcgmExporter"]["serviceMonitor"]["enabled"] is True
