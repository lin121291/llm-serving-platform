"""以假憑證離線執行 terraform plan，檢查會建立的資源。不會連線到 GCP。"""
import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def plan(module, tmp_path, variables):
    src = ROOT / "infra/modules" / module
    env = {**os.environ, "TF_DATA_DIR": str(tmp_path / "data"), "GOOGLE_OAUTH_ACCESS_TOKEN": "fake",
           "TF_PLUGIN_CACHE_DIR": str(ROOT / ".tools/terraform-plugins")}
    Path(env["TF_PLUGIN_CACHE_DIR"]).mkdir(parents=True, exist_ok=True)

    def tf(*args):
        r = subprocess.run(["terraform", f"-chdir={src}", *args], capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stderr
        return r.stdout

    tf("init", "-backend=false", "-input=false")
    tf("plan", "-input=false", "-refresh=false", f"-state={tmp_path}/none.tfstate", f"-out={tmp_path}/plan",
       *[f"-var={k}={v}" for k, v in variables.items()])
    changes = json.loads(tf("show", "-json", f"{tmp_path}/plan"))["resource_changes"]
    assert all(c["change"]["actions"] == ["create"] for c in changes)
    return {c["address"]: c["change"]["after"] for c in changes}


GKE_VARS = {
    "project_id": "p", "zone": "asia-east1-a", "cluster_name": "llm-dev",
    "network_id": "projects/p/global/networks/n",
    "subnet_id": "projects/p/regions/asia-east1/subnetworks/s",
    "pods_range_name": "pods", "services_range_name": "services",
}


@pytest.fixture(scope="module")
def gke(tmp_path_factory):
    return plan("gke", tmp_path_factory.mktemp("gke"), GKE_VARS)


def test_gpu_pool_is_spot_l4_and_scales_to_zero(gke):
    pool = gke["google_container_node_pool.gpu"]
    [scaling], [node] = pool["autoscaling"], pool["node_config"]
    assert (scaling["min_node_count"], scaling["max_node_count"]) == (0, 2)
    assert node["spot"] is True and node["machine_type"] == "g2-standard-4"
    [gpu] = node["guest_accelerator"]
    assert (gpu["type"], gpu["count"]) == ("nvidia-l4", 1)
    assert [(t["key"], t["value"], t["effect"]) for t in node["taint"]] == [("nvidia.com/gpu", "present", "NO_SCHEDULE")]


def test_system_pool_is_single_on_demand_node(gke):
    pool = gke["google_container_node_pool.system"]
    assert pool["node_count"] == 1
    assert pool["node_config"][0]["machine_type"] == "e2-standard-4"
    assert not pool["node_config"][0]["spot"]


def test_cluster_can_be_destroyed_and_has_no_managed_monitoring(gke):
    cluster = gke["google_container_cluster.this"]
    assert cluster["location"] == "asia-east1-a"
    assert cluster["deletion_protection"] is False
    [monitoring] = cluster["monitoring_config"]
    assert monitoring["enable_components"] == ["SYSTEM_COMPONENTS"]
    assert monitoring["managed_prometheus"][0]["enabled"] is False


def test_nodes_use_dedicated_minimal_service_account(gke):
    assert gke["google_project_iam_member.node"]["role"] == "roles/container.defaultNodeServiceAccount"
    assert "google_service_account.node" in gke


def test_everything_is_labelled_for_leftover_check(gke):
    assert gke["google_container_cluster.this"]["resource_labels"]["project"] == "llm-serving-platform"
    for pool in ("gpu", "system"):
        labels = gke[f"google_container_node_pool.{pool}"]["node_config"][0]["resource_labels"]
        assert labels["project"] == "llm-serving-platform"


def test_network_has_ranges_and_keeps_apis_on_destroy(tmp_path):
    r = plan("network", tmp_path, {"project_id": "p", "region": "asia-east1", "name": "llm-dev"})
    ranges = r["google_compute_subnetwork.this"]["secondary_ip_range"]
    assert {x["range_name"] for x in ranges} == {"pods", "services"}
    assert r["google_compute_network.this"]["auto_create_subnetworks"] is False
    apis = [v for k, v in r.items() if k.startswith("google_project_service.")]
    assert {a["service"] for a in apis} == {
        "compute.googleapis.com", "container.googleapis.com",
        # gke module 建立 service account 與 IAM 綁定時需要
        "iam.googleapis.com", "cloudresourcemanager.googleapis.com",
    }
    assert all(a["disable_on_destroy"] is False for a in apis)


def test_gke_installs_driver_by_default(gke):
    node = gke["google_container_node_pool.gpu"]["node_config"][0]
    driver = node["guest_accelerator"][0]["gpu_driver_installation_config"][0]
    assert driver["gpu_driver_version"] == "DEFAULT"
    assert node["image_type"] == "COS_CONTAINERD"


def test_operator_mode_leaves_driver_to_gpu_operator(tmp_path):
    pool = plan("gke", tmp_path, {**GKE_VARS, "gpu_driver_mode": "operator"})["google_container_node_pool.gpu"]
    [node] = pool["node_config"]
    driver = node["guest_accelerator"][0]["gpu_driver_installation_config"][0]
    assert driver["gpu_driver_version"] == "INSTALLATION_DISABLED"
    # Operator 的 driver 容器只支援 Ubuntu，且未簽章的核心模組無法在 Secure Boot 下載入
    assert node["image_type"] == "UBUNTU_CONTAINERD"
    assert node["shielded_instance_config"][0]["enable_secure_boot"] is False
    assert node["labels"]["gke-no-default-nvidia-gpu-device-plugin"] == "true"
    assert node["spot"] is True
    # 新 node 要等 Operator 裝好 driver 才有 GPU，不依賴從 0 擴展
    assert pool["autoscaling"][0]["min_node_count"] == 1
