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
