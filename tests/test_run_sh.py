import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

KUBECTL = """#!/bin/sh
case "$*" in
  *"config view"*) echo "minified for: $*" ;;
  *"get deployment vllm"*) printf '%s' '{"spec":{"replicas":1,"template":{"spec":{"containers":[{"image":"vllm/vllm-openai:v0.35.0","args":["--max-num-seqs","32"]}]}}}}' ;;
esac
"""
BENCH = """#!/bin/sh
printf '%s\\n' "$@" > "$ARGS_FILE"
"""


@pytest.fixture
def bench(tmp_path):
    """以假的 kubectl 與 llmdbenchmark 執行 run.sh，不接觸任何叢集。"""
    tool = tmp_path / "tool/.venv/bin"
    tool.mkdir(parents=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for path, text in ((bin_dir / "kubectl", KUBECTL), (tool / "llmdbenchmark", BENCH)):
        path.write_text(text)
        path.chmod(0o755)

    def call(*args, **env):
        return subprocess.run(
            ["benchmark/run.sh", *args], capture_output=True, text=True, cwd=ROOT,
            env={"PATH": f"{bin_dir}:{os.environ['PATH']}", "CTX": "ctx-a",
                 "LLMDBENCH_DIR": str(tmp_path / "tool"), "RESULTS_DIR": str(tmp_path / "raw"),
                 "ARGS_FILE": str(tmp_path / "args"), **env})
    call.tmp = tmp_path
    return call


def test_rejects_label_that_differs_from_live_deployment(bench):
    r = bench("compare", "8", "1")
    assert r.returncode != 0 and "32" in r.stderr
    assert not (bench.tmp / "args").exists()


def test_runs_with_limited_resources_and_records_environment(bench):
    r = bench("compare", "32", "2", GPU_NODE_HOURLY_USD="0.3", PRICE_CHECKED_ON="2026-12-13", GCP_ZONE="asia-east1-a")
    assert r.returncode == 0, r.stderr
    args = (bench.tmp / "args").read_text()
    for expected in ("harness.resources.cpu=2", "harness.resources.memory=4Gi", "images.benchmark.tag=v1.0.5",
                     "--no-pvc", "http://vllm.llm.svc.cluster.local:8000", "compare.yaml.in"):
        assert expected in args
    # --set 是 run 子指令的參數，放在前面會被拒絕
    assert args.index("\nrun\n") < args.index("--set")
    env = json.loads((bench.tmp / "raw/compare/mns32/run2/env.json").read_text())
    assert env["image"] == "vllm/vllm-openai:v0.35.0" and env["max_num_seqs"] == 32
    assert env["gpu_node_hourly_usd"] == "0.3" and env["zone"] == "asia-east1-a"


def test_refuses_to_overwrite_results(bench):
    assert bench("compare", "32", "1").returncode == 0
    assert bench("compare", "32", "1").returncode != 0
