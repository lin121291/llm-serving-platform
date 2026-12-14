import json
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def render(*extra):
    out = subprocess.run(
        ["helm", "template", "observability", "observability", "-n", "monitoring", *extra],
        capture_output=True, text=True, cwd=ROOT, check=True,
    ).stdout
    return {(d["kind"], d["metadata"]["name"]): d for d in yaml.safe_load_all(out) if d}


def test_rules_are_shipped_unmodified():
    source = yaml.safe_load((ROOT / "observability/rules/llm.yaml").read_text())
    assert render()[("PrometheusRule", "llm-serving")]["spec"] == source


def test_price_rule_only_when_price_is_set():
    assert ("PrometheusRule", "llm-price") not in render()
    rule = render("--set", "gpuNodeHourlyUsd=0.36")[("PrometheusRule", "llm-price")]
    assert rule["spec"]["groups"][0]["rules"][0]["expr"] == "vector(0.36)"


def test_dashboard_has_required_panels():
    cm = render()[("ConfigMap", "llm-dashboard")]
    assert cm["metadata"]["labels"]["grafana_dashboard"] == "1"
    panels = json.loads(cm["data"]["llm.json"])["panels"]
    exprs = " ".join(t["expr"] for p in panels for t in p["targets"])
    assert len(panels) == 8
    for metric in [
        # dcgm-exporter 4.x 改名為 _RATIO（0~1）
        "DCGM_FI_DEV_GPU_UTIL_RATIO", "vllm:kv_cache_usage_perc", "vllm:num_requests_waiting",
        "vllm:num_requests_running", "vllm:time_to_first_token_seconds_bucket",
        "vllm:inter_token_latency_seconds_bucket", "llm:output_tokens:rate5m",
        "llm:cost_usd_per_million_output_tokens", "llm:gpu_nodes:count",
        "kube_deployment_status_replicas_ready",
    ]:
        assert metric in exprs
