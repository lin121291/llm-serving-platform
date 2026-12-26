import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def render(env, *extra, release="vllm"):
    """回傳 chart 算繪結果，以 kind 為 key。"""
    out = subprocess.run(
        ["helm", "template", release, "deploy/charts/vllm", "-n", "llm",
         "-f", f"deploy/environments/{env}/{release}.yaml", *extra],
        capture_output=True, text=True, cwd=ROOT, check=True,
    ).stdout
    return {d["kind"]: d for d in yaml.safe_load_all(out) if d}


def container(env, *extra):
    return render(env, *extra)["Deployment"]["spec"]["template"]["spec"]["containers"][0]


def test_replicas_owned_by_keda():
    assert "replicas" not in render("dev")["Deployment"]["spec"]


def test_replicas_set_when_keda_disabled():
    r = render("dev", "--set", "keda.enabled=false")
    assert r["Deployment"]["spec"]["replicas"] == 1
    assert "ScaledObject" not in r


def test_rollout_never_needs_extra_gpu():
    s = render("dev")["Deployment"]["spec"]["strategy"]["rollingUpdate"]
    assert s == {"maxSurge": 0, "maxUnavailable": 1}


def test_scaled_object():
    so = render("dev")["ScaledObject"]["spec"]
    assert so["scaleTargetRef"]["name"] == "vllm"
    assert (so["minReplicaCount"], so["maxReplicaCount"]) == (1, 2)
    t = so["triggers"][0]["metadata"]
    assert t["serverAddress"] == "http://prometheus-operated.monitoring.svc:9090"
    assert t["query"] == 'sum(vllm:num_requests_waiting{job="llm/vllm"})'
    assert t["threshold"] == "5"
    down = so["advanced"]["horizontalPodAutoscalerConfig"]["behavior"]["scaleDown"]
    assert down["stabilizationWindowSeconds"] == 300
    assert "cooldownPeriod" not in so


def test_dev_args_and_gpu():
    c = container("dev")
    a = " ".join(c["args"])
    assert c["image"] == "vllm/vllm-openai:v0.35.0"
    assert "Qwen/Qwen2.5-7B-Instruct-AWQ" in a
    assert "--max-model-len 8192" in a and "--max-num-seqs 32" in a
    assert "--revision b25037543e9394b818fdfca67ab2a00ecc7dd641" in a
    assert c["resources"]["limits"]["nvidia.com/gpu"] == 1


def test_max_num_seqs_is_one_value():
    a = " ".join(container("dev", "--set", "maxNumSeqs=128")["args"])
    assert "--max-num-seqs 128" in a and "--max-num-seqs 32" not in a


def test_local_has_no_gpu():
    c = container("local")
    assert c["image"] == "ghcr.io/llm-d/llm-d-inference-sim:v1.0.0"
    assert "nvidia.com/gpu" not in c["resources"].get("limits", {})


def test_names_used_by_monitoring():
    r = render("dev")
    c = container("dev")
    assert c["name"] == "vllm" and c["ports"][0]["name"] == "http"
    assert r["Service"]["metadata"]["name"] == "vllm"
    assert r["Service"]["spec"]["ports"][0]["port"] == 8000
    ep = r["PodMonitor"]["spec"]["podMetricsEndpoints"][0]
    assert ep["port"] == "http" and ep["path"] == "/metrics"


def test_startup_allows_20_minutes_and_no_liveness():
    c = container("dev")
    assert c["startupProbe"]["periodSeconds"] * c["startupProbe"]["failureThreshold"] == 1200
    assert "livenessProbe" not in c


def test_service_links_disabled():
    # Service 名為 vllm 時，Kubernetes 會注入 VLLM_PORT=tcp://...，
    # 而 vLLM 會把 VLLM_PORT 當成自己的設定並啟動失敗。
    assert render("dev")["Deployment"]["spec"]["template"]["spec"]["enableServiceLinks"] is False


def test_second_model_is_isolated_from_the_first():
    a, b = render("dev"), render("dev", release="vllm-small")
    for kind in ("Deployment", "Service", "PodMonitor", "ScaledObject"):
        assert (a[kind]["metadata"]["name"], b[kind]["metadata"]["name"]) == ("vllm", "vllm-small")
    pod_labels = lambda r: r["Deployment"]["spec"]["template"]["metadata"]["labels"]
    for kind in ("Service", "PodMonitor"):
        sel = b[kind]["spec"]["selector"]
        assert sel.get("matchLabels", sel) == pod_labels(b) != pod_labels(a)
    so = b["ScaledObject"]["spec"]
    assert so["scaleTargetRef"]["name"] == "vllm-small"
    assert 'job="llm/vllm-small"' in so["triggers"][0]["metadata"]["query"]


def test_second_model_is_pinned_and_uses_one_gpu():
    r = render("dev", release="vllm-small")
    c = r["Deployment"]["spec"]["template"]["spec"]["containers"][0]
    a = " ".join(c["args"])
    assert "Qwen/Qwen2.5-1.5B-Instruct" in a
    assert "--revision 989aa7980e4cf806f80c7fef2b1adb7bc71aa306" in a
    assert c["resources"]["limits"]["nvidia.com/gpu"] == 1
    assert r["ScaledObject"]["spec"]["maxReplicaCount"] == 1


def test_dev_tolerates_gpu_node_taint():
    for release in ("vllm", "vllm-small"):
        pod = render("dev", release=release)["Deployment"]["spec"]["template"]["spec"]
        assert [t["key"] for t in pod["tolerations"]] == ["nvidia.com/gpu"]
    assert "tolerations" not in render("local")["Deployment"]["spec"]["template"]["spec"]
