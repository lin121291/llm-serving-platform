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
