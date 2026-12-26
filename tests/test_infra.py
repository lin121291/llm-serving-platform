"""以假憑證離線執行 terraform plan，檢查會建立的資源。不會連線到 AWS。"""
import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

PROVIDER = """
provider "aws" {
  region                      = "us-west-2"
  access_key                  = "fake"
  secret_key                  = "fake"
  skip_credentials_validation = true
  skip_requesting_account_id  = true
  skip_metadata_api_check     = true
  endpoints { ssm = "%s" }
}
"""


def plan(module, tmp_path, variables, ssm="http://127.0.0.1:9"):
    src = tmp_path / "module"
    shutil.copytree(ROOT / "infra/modules" / module, src, ignore=shutil.ignore_patterns(".terraform"))
    (src / "provider.tf").write_text(PROVIDER % ssm)
    env = {**{k: v for k, v in os.environ.items() if not k.startswith("AWS_")},
           "TF_PLUGIN_CACHE_DIR": str(ROOT / ".tools/terraform-plugins")}
    Path(env["TF_PLUGIN_CACHE_DIR"]).mkdir(parents=True, exist_ok=True)
    (tmp_path / "vars.json").write_text(json.dumps(variables))

    def tf(*args):
        r = subprocess.run(["terraform", f"-chdir={src}", *args], capture_output=True, text=True, env=env)
        assert r.returncode == 0, r.stderr
        return r.stdout

    tf("init", "-backend=false", "-input=false", "-lockfile=readonly")
    tf("plan", "-input=false", f"-out={tmp_path}/plan", f"-var-file={tmp_path}/vars.json")
    changes = [c for c in json.loads(tf("show", "-json", f"{tmp_path}/plan"))["resource_changes"]
               if c["mode"] == "managed"]
    assert all(c["change"]["actions"] == ["create"] for c in changes)
    return {c["address"]: c["change"]["after"] for c in changes}


EKS_VARS = {"cluster_name": "llm-dev", "subnet_ids": ["subnet-a", "subnet-d"], "node_subnet_id": "subnet-d",
            "gpu_subnet_ids": ["subnet-a", "subnet-c", "subnet-d"]}


@pytest.fixture(scope="module")
def eks(tmp_path_factory):
    return plan("eks", tmp_path_factory.mktemp("eks"), EKS_VARS)


@pytest.fixture
def fake_ssm():
    """回傳固定 image ID 的 SSM，並記錄查詢的參數名稱。"""
    names = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            name = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["Name"]
            names.append(name)
            body = json.dumps({"Parameter": {"Name": name, "Type": "String", "Value": "ami-ubuntu", "Version": 1,
                                             "ARN": "arn:aws:ssm:us-west-2::parameter" + name}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/x-amz-json-1.1")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", names
    server.shutdown()


def test_gpu_group_is_spot_l4_and_scales_to_zero(eks):
    group = eks["aws_eks_node_group.gpu"]
    [scaling] = group["scaling_config"]
    assert (scaling["min_size"], scaling["desired_size"], scaling["max_size"]) == (0, 0, 2)
    assert group["capacity_type"] == "SPOT" and group["instance_types"] == ["g6.xlarge"]
    assert group["labels"] == {"k8s.amazonaws.com/accelerator": "nvidia"}
    assert [(t["key"], t["value"], t["effect"]) for t in group["taint"]] == [("nvidia.com/gpu", "present", "NO_SCHEDULE")]


def test_system_group_is_single_on_demand_node(eks):
    group = eks["aws_eks_node_group.system"]
    [scaling] = group["scaling_config"]
    assert (scaling["min_size"], scaling["max_size"]) == (1, 1)
    assert group["instance_types"] == ["m6i.xlarge"] and group["capacity_type"] == "ON_DEMAND"


def test_gpu_nodes_can_use_every_zone(eks):
    # spot 常在單一可用區缺貨
    assert set(eks["aws_eks_node_group.gpu"]["subnet_ids"]) == {"subnet-a", "subnet-c", "subnet-d"}
    assert eks["aws_eks_node_group.system"]["subnet_ids"] == ["subnet-d"]


def test_cluster_can_be_destroyed_and_avoids_extended_support(eks):
    cluster = eks["aws_eks_cluster.this"]
    assert cluster["deletion_protection"] is False
    assert cluster["upgrade_policy"][0]["support_type"] == "STANDARD"


def test_nodes_use_minimal_managed_policies(eks):
    attached = {v["policy_arn"].rsplit("/", 1)[1] for k, v in eks.items()
                if k.startswith("aws_iam_role_policy_attachment.node")}
    assert attached == {"AmazonEKSWorkerNodePolicy", "AmazonEKS_CNI_Policy", "AmazonEC2ContainerRegistryPullOnly"}


def test_autoscaler_can_only_resize_this_cluster(eks):
    association = eks["aws_eks_pod_identity_association.autoscaler"]
    assert (association["namespace"], association["service_account"]) == ("kube-system", "cluster-autoscaler")
    for s in json.loads(eks["aws_iam_role_policy.autoscaler"]["policy"])["Statement"]:
        writes = [a for a in s["Action"] if not a.split(":")[1].startswith(("Describe", "Get"))]
        if writes:
            assert s["Condition"]["StringEquals"] == {
                "aws:ResourceTag/k8s.io/cluster-autoscaler/llm-dev": "owned"}


def test_instances_and_volumes_are_tagged_for_leftover_check(eks):
    for group in ("gpu", "system"):
        specs = eks[f"aws_launch_template.{group}"]["tag_specifications"]
        assert {s["resource_type"] for s in specs} == {"instance", "volume"}
        assert all(s["tags"]["project"] == "llm-serving-platform" for s in specs)


def test_network_spans_two_zones_without_nat(tmp_path):
    r = plan("network", tmp_path, {"name": "llm-dev", "zones": ["us-west-2d", "us-west-2a"]})
    subnets = [v for k, v in r.items() if k.startswith("aws_subnet.")]
    assert {s["availability_zone"] for s in subnets} == {"us-west-2a", "us-west-2d"}
    assert len({s["cidr_block"] for s in subnets}) == 2
    assert all(s["map_public_ip_on_launch"] for s in subnets)
    assert not any("nat_gateway" in k or "aws_eip" in k for k in r)


def test_aws_image_provides_driver_by_default(eks):
    assert eks["aws_eks_node_group.gpu"]["ami_type"] == "AL2023_x86_64_NVIDIA"
    assert not eks["aws_launch_template.gpu"].get("image_id")


def test_operator_mode_leaves_driver_to_gpu_operator(tmp_path, fake_ssm):
    endpoint, names = fake_ssm
    r = plan("eks", tmp_path, {**EKS_VARS, "gpu_driver_mode": "operator"}, ssm=endpoint)
    group = r["aws_eks_node_group.gpu"]
    assert group["ami_type"] == "CUSTOM" and group["capacity_type"] == "SPOT"
    assert r["aws_launch_template.gpu"]["image_id"] == "ami-ubuntu"
    assert "/ubuntu/eks/24.04/1.37/" in names[0]
    # 新 node 要等 Operator 裝好 driver 才有 GPU，不依賴從 0 擴展
    assert group["scaling_config"][0]["min_size"] == 1


def test_operator_bootstrap_script():
    # 腳本含叢集建立後才有的值，plan 看不到內容，所以檢查原始碼
    source = (ROOT / "infra/modules/eks/main.tf").read_text()
    script = source.split("base64encode(<<-EOT")[1].split("EOT")[0]
    for expected in ("/etc/eks/bootstrap.sh", "--apiserver-endpoint", "--b64-cluster-ca", "--node-labels=",
                     "--register-with-taints=nvidia.com/gpu=present:NoSchedule"):
        assert expected in script
