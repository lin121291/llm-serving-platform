# LLM Serving Platform v1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 GKE L4 spot 上跑一個會自動擴縮、有看板與告警的 vLLM 服務，量出效能與成本，並寫成文章。

**Architecture:** 同一份 helmfile 與 vLLM chart 用在兩個環境：`local`（kind 加模擬器）和 `dev`（GKE 加真實 vLLM）。KEDA 依等待佇列調整 replica，Pending pod 再觸發 GKE 增加 GPU node。基礎設施由 Terragrunt 管理，壓測使用 `llm-d-benchmark` 的 run-only 模式。

**Tech Stack:** Terraform、Terragrunt、GKE、helmfile、Helm、KEDA、kube-prometheus-stack、dcgm-exporter、vLLM、llm-d-inference-sim、llm-d-benchmark、Python（uv、pytest）

**Spec:** `docs/superpowers/specs/2026-12-13-v1-vertical-slice-design.md`

## Global Constraints

- 固定版本：vLLM `v0.35.0`、模擬器 `v1.0.0`、kube-prometheus-stack `96.2.1`、KEDA `2.21.1`、dcgm-exporter `4.10.0`、google provider `~> 8.0`。不得使用 `latest`。
- 模型 `Qwen/Qwen2.5-7B-Instruct-AWQ`，revision `b25037543e9394b818fdfca67ab2a00ecc7dd641`，`--max-model-len 8192`。
- 預設 zone `asia-east1-a`，必須是變數；備援 `us-central1-a`。
- System pool `e2-standard-4` x1；GPU pool `g2-standard-4` spot，autoscaling 0~2。
- KEDA：threshold 5、min 1、max 2、scale-down stabilization 300 秒。
- TTFT 告警：p95 超過 2 秒並持續 5 分鐘。預算告警 US$30。
- Namespace：`llm`（vLLM）、`monitoring`、`keda`、`bench`。
- 所有 kubectl、helm、helmfile 指令都明確指定 context，不依賴 current-context。
- Project ID、帳單資訊不得 commit；從 `.env` 讀取，`.env` 列入 `.gitignore`。
- 不建立對外服務入口；不做 LoRA、GitHub Actions、第二個模型、SGLang、縮到 0；prod 不 apply。
- `terragrunt apply`、`make up ENV=dev` 會產生費用，執行前要取得使用者同意。push、發文由使用者執行。

## Review Focus

1. `helm upgrade` 時 KEDA 已擴到 2：replica 不得被重設為 1。（Task 2）
2. 更新 vLLM 參數時兩張 GPU 都在使用：rollout 不得因為等第三張 GPU 而卡住。（Task 2）
3. 沒有流量：cost per token 不得顯示無限大或 NaN。（Task 3）
4. kubectl 目前指向別的叢集：`make up/down` 不得動到它。（Task 1）
5. 擴到 2 個 replica 後，既有的 keep-alive 連線可能全部留在舊 pod：要確認新 pod 真的有收到請求。（Task 8）

## File Structure

| 路徑 | 職責 |
|---|---|
| `Makefile`、`.env.example`、`.tool-versions` | 指令入口、環境變數範例、工具版本 |
| `deploy/helmfile.yaml.gotmpl` | 所有 release 與相依順序 |
| `deploy/environments/{local,dev}/*.yaml` | 各環境的 values |
| `deploy/charts/vllm/` | Deployment、Service、PodMonitor、ScaledObject |
| `observability/` | Helm chart：`rules/`、`dashboards/`、`tests/` |
| `infra/modules/{network,gke}/` | Terraform modules |
| `infra/live/{root.hcl,dev,prod}` | Terragrunt 設定 |
| `benchmark/` | workload、執行腳本、`summarize.py`、負載產生器 |
| `results/` | 壓測摘要 |
| `tests/` | chart 與 Python 測試 |

---

### Task 0: 配額與帳務（使用者操作，可與 Task 1~4 同時進行）

- [ ] **Step 1:** 確認 GCP project 已連結付費帳單。免費試用帳號預設沒有 GPU 配額。
- [ ] **Step 2:** 在 Console 的 Quotas 頁面申請 `asia-east1` 的 preemptible/spot NVIDIA L4 配額 2，以及 all-regions GPU 配額 2。
- [ ] **Step 3:** 建立 US$30 的預算告警。
- [ ] **Step 4:** 從 GCP 官方價目表查出 `g2-standard-4` spot 在該區域的每小時單價，連同查詢日期填入 `.env` 的 `GPU_NODE_HOURLY_USD`、`PRICE_CHECKED_ON`。

### Task 1: Repo 骨架與本機叢集

**Files:** Create `Makefile`、`.env.example`、`.gitignore`、`.tool-versions`、`deploy/helmfile.yaml.gotmpl`、`deploy/environments/{local,dev}/{kps,keda}.yaml`、`tests/test_makefile.py`、`pyproject.toml`、`README.md`

**Interfaces:**
- Produces: `make cluster-local`、`make up ENV=<local|dev>`、`make down ENV=<local|dev>`、`make test`。`ENV` 預設 `local`。
- Produces: context 名稱。local 為 `kind-llm-local`；dev 為 `gke_$(GCP_PROJECT)_$(GCP_ZONE)_llm-dev`。
- Produces: Prometheus 位址 `http://prometheus-operated.monitoring.svc:9090`。

- [ ] **Step 1:** 安裝 helmfile、terragrunt（`brew install helmfile terragrunt`），`git init -b main`，把實際版本寫入 `.tool-versions`。
- [ ] **Step 2: 寫會失敗的測試。** 用 `make -n` 檢查展開後的指令：

```python
def dry(*args, **env):
    return subprocess.run(["make", "-n", "ENV_FILE=/dev/null", *args], capture_output=True, text=True,
                          env={"PATH": os.environ["PATH"], **env})

def test_local_targets_kind_context():
    assert "--kube-context kind-llm-local" in dry("up", "ENV=local").stdout

def test_dev_targets_gke_context():
    out = dry("up", "ENV=dev", GCP_PROJECT="p", GCP_ZONE="asia-east1-a", GPU_NODE_HOURLY_USD="1").stdout
    assert "--kube-context gke_p_asia-east1-a_llm-dev" in out

def test_dev_requires_project():
    r = dry("up", "ENV=dev")
    assert r.returncode != 0 and "GCP_PROJECT" in r.stderr
```

- [ ] **Step 3:** 執行 `uv run pytest tests/test_makefile.py -v`，預期 FAIL。
- [ ] **Step 4: 寫 Makefile。** 用 `-include .env`；`ENV=dev` 缺少 `GCP_PROJECT`、`GCP_ZONE`、`GPU_NODE_HOURLY_USD` 時以 `$(error)` 中止。測試執行時不得讀到真實 `.env`，所以提供 `ENV_FILE ?= .env`。部署指令是 `helmfile --kube-context $(CTX) -e $(ENV) sync`（不需要 helm-diff）。`down ENV=local` 等於 `kind delete cluster --name llm-local`。
- [ ] **Step 5: 寫 helmfile。** Release `kps`（`monitoring`）與 `keda`（`keda`），都設 `wait: true`。kps values：
  - `prometheusSpec` 的 `podMonitorSelectorNilUsesHelmValues`、`serviceMonitorSelectorNilUsesHelmValues`、`ruleSelectorNilUsesHelmValues` 都設 `false`。
  - Prometheus 不使用 PVC，retention `2d`，memory request `512Mi`。
  - Grafana dashboard sidecar 啟用，label `grafana_dashboard: "1"`。
- [ ] **Step 6:** 再跑測試，預期 3 個 PASS。
- [ ] **Step 7:** 執行 `make cluster-local && make up`，再執行 `kubectl --context kind-llm-local get pods -A`。預期 `monitoring`、`keda` 的 pod 全部 Running。若 helmfile 與本機的 Helm 4 不相容，改裝 Helm 3 並記入 `.tool-versions`。
- [ ] **Step 8:** Commit：`feat: bootstrap repo with local monitoring and KEDA`

### Task 2: vLLM chart 與擴縮

**Files:** Create `deploy/charts/vllm/{Chart.yaml,values.yaml,templates/*.yaml}`、`deploy/environments/{local,dev}/vllm.yaml`、`benchmark/loadgen.py`、`tests/test_vllm_chart.py`；Modify `deploy/helmfile.yaml.gotmpl`

**Interfaces:**
- Consumes: Task 1 的 helmfile 與 Prometheus 位址。
- Produces: Deployment、Service、ScaledObject 都命名為 `vllm`，namespace `llm`；Service port 8000；container 名稱 `vllm`，port 名稱 `http`。
- Produces: values `image.{repository,tag}`、`command`（list）、`args`（list）、`maxNumSeqs`（int）、`resources`、`keda.{enabled,threshold,min,max,scaleDownSeconds}`、`startupFailureThreshold`。
- Produces: `benchmark/loadgen.py --url URL --model NAME --concurrency N --duration SECONDS`，只用標準函式庫，結束時印出成功與失敗數。

- [ ] **Step 1: 寫會失敗的測試。** `render(env)` 執行 `helm template vllm deploy/charts/vllm -n llm -f deploy/environments/<env>/vllm.yaml`，回傳以 kind 為 key 的 dict：

```python
def test_replicas_owned_by_keda():
    assert "replicas" not in render("dev")["Deployment"]["spec"]

def test_rollout_never_needs_extra_gpu():
    s = render("dev")["Deployment"]["spec"]["strategy"]["rollingUpdate"]
    assert s == {"maxSurge": 0, "maxUnavailable": 1}

def test_scaled_object():
    so = render("dev")["ScaledObject"]["spec"]
    assert (so["minReplicaCount"], so["maxReplicaCount"]) == (1, 2)
    t = so["triggers"][0]["metadata"]
    assert t["query"] == 'sum(vllm:num_requests_waiting{namespace="llm"})'
    assert t["threshold"] == "5"
    down = so["advanced"]["horizontalPodAutoscalerConfig"]["behavior"]["scaleDown"]
    assert down["stabilizationWindowSeconds"] == 300
    assert "cooldownPeriod" not in so

def test_dev_args_and_gpu():
    c = render("dev")["Deployment"]["spec"]["template"]["spec"]["containers"][0]
    a = " ".join(c["args"])
    assert "--max-model-len 8192" in a and "--max-num-seqs 32" in a
    assert "--revision b25037543e9394b818fdfca67ab2a00ecc7dd641" in a
    assert c["resources"]["limits"]["nvidia.com/gpu"] == 1

def test_local_has_no_gpu():
    c = render("local")["Deployment"]["spec"]["template"]["spec"]["containers"][0]
    assert "nvidia.com/gpu" not in c["resources"].get("limits", {})
```

- [ ] **Step 2:** 執行 `uv run pytest tests/test_vllm_chart.py -v`，預期 FAIL。
- [ ] **Step 3: 寫 chart 與 values。**
  - dev：image `vllm/vllm-openai:v0.35.0`，`maxNumSeqs: 32`，memory request 10Gi、limit 12Gi，`/dev/shm` 用 `emptyDir` `medium: Memory`（上限 2Gi）。
  - local：image `ghcr.io/llm-d/llm-d-inference-sim:v1.0.0`，`maxNumSeqs: 2`，TTFT 500ms、inter-token latency 50ms；參數格式以該版本 `docs/configuration.md` 為準。
  - startup、readiness probe 都用 `/health`；startup 週期 10 秒，dev 的 `startupFailureThreshold: 120`（20 分鐘）。
  - 不設 liveness probe，避免高負載時被誤殺。
- [ ] **Step 4:** 在 helmfile 加入 release `vllm`，`needs` 為 `monitoring/kps`、`keda/keda`。再跑測試，預期全部 PASS。
- [ ] **Step 5:** `make up` 後檢查 `/metrics`，確認這 5 個名稱存在：`vllm:num_requests_waiting`、`vllm:kv_cache_usage_perc`、`vllm:time_to_first_token_seconds_bucket`、`vllm:inter_token_latency_seconds_bucket`、`vllm:generation_tokens_total`。
- [ ] **Step 6:** 寫 `loadgen.py`，經 port-forward 以 concurrency 30 打 180 秒。預期 `kubectl --context kind-llm-local -n llm get hpa -w` 出現 1→2；停止負載約 5 分鐘後回到 1。
- [ ] **Step 7:** replica 為 2 時再執行一次 `make up`，預期 replica 仍是 2。
- [ ] **Step 8:** Commit：`feat: add vLLM chart with queue-based autoscaling`

### Task 3: 規則、告警與看板

**Files:** Create `observability/{Chart.yaml,values.yaml,rules/llm.yaml,dashboards/llm.json,tests/llm_test.yaml,templates/{rules,dashboards,price}.yaml}`；Modify helmfile、Makefile

**Interfaces:**
- Consumes: Task 2 的 namespace、container 名稱與指標。
- Produces: recording rules `llm:gpu_nodes:count`、`llm:output_tokens:rate5m`、`llm:ttft_seconds:p95`、`llm:itl_seconds:p95`、`llm:cost_usd_per_million_output_tokens`，以及由 value `gpuNodeHourlyUsd` 產生的 `llm:gpu_node_hourly_usd`。
- Produces: 告警 `VLLMHighTTFT`、`VLLMOOMKilled`；`make test` 會加跑 promtool。

- [ ] **Step 1: 寫會失敗的 promtool 測試** `tests/llm_test.yaml`，涵蓋：
  - 1 個 GPU node、單價 0.36、每秒 100 output token → 成本為 `1.0`。
  - 有 node、token rate 為 0 → 成本沒有任何 sample。
  - TTFT p95 為 3 秒：第 4 分鐘未觸發，超過 5 分鐘後觸發 `VLLMHighTTFT`。
  - container `vllm` 的 last terminated reason 是 OOMKilled → 觸發 `VLLMOOMKilled`；其他 container 不觸發。
- [ ] **Step 2:** 用固定版本的 `prom/prometheus` image 執行 `promtool test rules`，預期 FAIL。
- [ ] **Step 3: 寫規則。** 成本的算式：

```
(llm:gpu_nodes:count * llm:gpu_node_hourly_usd)
  / ((llm:output_tokens:rate5m > 0) * 3600) * 1e6
```

  - `llm:gpu_nodes:count` = `count(kube_node_status_allocatable{resource="nvidia_com_gpu"} > 0)`
  - p95 用 `histogram_quantile(0.95, sum by (le) (rate(..._bucket{namespace="llm"}[5m])))`
  - OOM 用 `kube_pod_container_status_last_terminated_reason{reason="OOMKilled",namespace="llm",container="vllm"} == 1`
- [ ] **Step 4:** 再跑測試，預期 PASS。
- [ ] **Step 5: 寫 dashboard**，8 個面板：GPU 使用率（`DCGM_FI_DEV_GPU_UTIL`）、KV cache、waiting/running requests、TTFT p50/p95、ITL p50/p95、output tokens/s、成本、replica 數與 GPU node 數。chart 用 `.Files.Get` 把原始檔包成 ConfigMap 與 PrometheusRule。
- [ ] **Step 6:** `make up` 後在 Grafana 確認：有負載時，除了 GPU 使用率、成本與 GPU node 數，其他面板都有資料。
- [ ] **Step 7:** 暫時把模擬器 TTFT 調為 3 秒並持續送請求，確認 `VLLMHighTTFT` 進入 firing，截圖存到 `results/screenshots/`，再還原設定。
- [ ] **Step 8:** Commit：`feat: add LLM recording rules, alerts and dashboard`

### Task 4: 壓測設定與結果整理

**Files:** Create `benchmark/workloads/{compare,scale}.yaml.in`、`benchmark/run.sh`、`benchmark/summarize.py`、`tests/test_summarize.py`、`tests/fixtures/`

**Interfaces:**
- Produces: `cost_per_million(hourly_usd: float, nodes: int, output_tokens_per_s: float) -> float | None`，吞吐量小於等於 0 時回傳 `None`。
- Produces: `load_reports(root: Path) -> list[Row]`，遞迴讀取 `benchmark_report_v0.2,_*.yaml`；`Row` 含 `max_num_seqs, run, stage, concurrency, output_tps, ttft_p50, ttft_p95, itl_mean, itl_p95, usd_per_million`。
- Produces: CLI `uv run benchmark/summarize.py results/raw/<experiment> --hourly-usd X` 輸出 `summary.csv` 與 Markdown 表格。
- Produces: `benchmark/run.sh <compare|scale> <max_num_seqs> <run_number>`，context 來自 `CTX`，輸出到 `results/raw/<experiment>/mns<max_num_seqs>/run<run_number>/`。

- [ ] **Step 1: 寫會失敗的測試。** fixture 取自 `llm-d-benchmark` 的 `br_v0_2_example.yaml`，裁到只剩會用到的欄位：

```python
def test_cost():
    assert cost_per_million(0.36, 1, 100) == pytest.approx(1.0)

def test_cost_without_throughput():
    assert cost_per_million(0.36, 1, 0) is None

def test_missing_percentile_is_none(tmp_path):
    # 報告缺少 inter_token_latency.p95 時
    assert load_reports(fixture_without_itl_p95(tmp_path))[0].itl_p95 is None

def test_empty_dir_fails(tmp_path):
    with pytest.raises(SystemExit):
        main([str(tmp_path), "--hourly-usd", "0.36"])
```

- [ ] **Step 2:** 執行測試，預期 FAIL；實作後預期 PASS。欄位位於 `results.request_performance.aggregate.{throughput.output_token_rate, latency.time_to_first_token, latency.inter_token_latency}` 與 `scenario.load.standardized.{stage,concurrency}`。
- [ ] **Step 3: 寫 workload**，格式參照 `random_concurrent.yaml.in`。兩份都是 input mean 512（min 128、max 1024、std 128）、output mean 128（min 32、max 256、std 32）、`ignore_eos: true`。
  - `compare`：concurrency 8、32、128，各 160、640、1280 個請求。
  - `scale`：先 concurrency 4，再以 128 持續。請求數在 Task 7 量到冷啟動時間後決定。
- [ ] **Step 4: 寫 `run.sh`**，核心指令如下。在固定 commit 的 `llm-d-benchmark` checkout 執行，路徑由 `LLMDBENCH_DIR` 指定。該工具預設 image tag 是 `nightly`，要用 `--set images.benchmark.tag=` 固定成實作當天的明確版本。

```bash
llmdbenchmark --spec gpu --workspace "$OUT" \
  --set harness.resources.cpu=2 --set harness.resources.memory=4Gi \
  --set harness.resources.memoryLimit=8Gi \
  run -p bench --no-pvc -U http://vllm.llm.svc.cluster.local:8000 \
  -m Qwen/Qwen2.5-7B-Instruct-AWQ -l inference-perf -w "$WORKLOAD"
```

  腳本另外寫出 `env.json`：vLLM 版本、`max_num_seqs`、zone、單價、查價日期、開始時間。執行前若目前 context 不等於 `CTX` 就中止，因為 `llmdbenchmark` 使用 current-context。
- [ ] **Step 5:** 在 kind 上對模擬器跑一次小型 `compare`，確認能產生報告且 `summarize.py` 能讀取。若壓測 image 不支援 arm64，這步改到 Task 6 完成後在 GKE 執行。
- [ ] **Step 6:** Commit：`feat: add benchmark runner and report summary`

### Task 5: Terraform modules 與 Terragrunt

**Files:** Create `infra/modules/{network,gke}/{main,variables,outputs,versions}.tf`、`infra/live/root.hcl`、`infra/live/{dev,prod}/{env.hcl,network/terragrunt.hcl,gke/terragrunt.hcl}`；Modify Makefile

**Interfaces:**
- network 輸入 `project_id, region, name`；輸出 `network_id, subnet_id, pods_range_name, services_range_name`。
- gke 輸入上述輸出加 `zone, cluster_name, system_machine_type, gpu_machine_type, gpu_max_nodes`；輸出 `cluster_name, zone`。
- Produces: `make infra-validate`、`make infra-plan`、`make infra-apply`、`make infra-destroy`。

- [ ] **Step 1: network module。** VPC、subnet（含 pods、services secondary range），啟用 `compute`、`container` API，`disable_on_destroy = false`。
- [ ] **Step 2: gke module。**
  - Zonal cluster，`deletion_protection = false`，移除 default node pool，release channel `REGULAR`。
  - 專用 node service account，只給 `roles/container.defaultNodeServiceAccount`。
  - `monitoring_config` 只含 `SYSTEM_COMPONENTS`，managed Prometheus 關閉。新版 GKE 預設會開啟代管的 DCGM，Task 6 要確認它沒有啟用。
  - GPU pool：spot、`nvidia-l4` x1、driver `DEFAULT`、disk 100GB `pd-balanced`、autoscaling 0~2、taint `nvidia.com/gpu=present:NoSchedule`。
  - 所有資源帶 label `project=llm-serving-platform`。
- [ ] **Step 3: Terragrunt。** `root.hcl` 設定 GCS backend，bucket 為 `${GCP_PROJECT}-llm-tfstate`，project 與 zone 用 `get_env`。dev 的 cluster 名稱是 `llm-dev`，prod 是 `llm-prod`。`gke` 依賴 `network`，並提供 `mock_outputs` 給 validate 與 plan。
- [ ] **Step 4:** 執行 `make infra-validate`（`terraform fmt -check`、`terragrunt hcl fmt --check`、各 module `terraform validate`），預期 PASS。若 provider 不支援本機的 Terraform 1.5.7，改裝較新版本並更新 `.tool-versions`。
- [ ] **Step 5:** 執行 `make infra-plan`。預期只有新增、沒有刪除，且只涵蓋 dev。
- [ ] **Step 6:** Commit：`feat: add GKE infrastructure with Terragrunt`

### Task 6: 建立 dev 環境並完整部署

**前置條件：** Task 0 的配額已核准，且使用者同意開始計費。

**Files:** Create `deploy/environments/dev/dcgm.yaml`、`scripts/check-leftovers.sh`；Modify helmfile、Makefile

**Interfaces:**
- Produces: `make up ENV=dev` 依序執行 infra apply、取得憑證、helmfile sync。`make down ENV=dev` 依序執行 helmfile destroy、infra destroy、`check-leftovers.sh`。

- [ ] **Step 1:** 只建立基礎設施，確認 system node Ready、GPU pool 為 0 台，且 `kubectl get pods -A` 在安裝自己的 exporter 之前沒有任何 DCGM pod。
- [ ] **Step 2: 加入 dcgm-exporter release**（僅 dev，`monitoring`）。GKE 的 driver 位於 `/home/kubernetes/bin/nvidia`，掛載到 `/usr/local/nvidia`，並設 `LD_LIBRARY_PATH=/usr/local/nvidia/lib64`、`privileged: true`、tolerate 所有 taint、node affinity `cloud.google.com/gke-accelerator` Exists。`system-node-critical` 若被 namespace 配額擋下，改用空的 priorityClassName。
- [ ] **Step 3: 寫 `check-leftovers.sh`**：列出帶有專案 label 的 VM、磁碟與叢集，有任何殘留就列出並以非 0 結束。
- [ ] **Step 4:** 部署 vLLM，等待 GPU node 加入。驗證：
  - `/v1/completions` 回傳 200。
  - 看板 8 個面板都有資料。
  - 從建立 pod 到 Ready 的冷啟動時間已記入 `results/cold-start.md`，分成 node、image、模型載入三段。
- [ ] **Step 5:** 把 vLLM 的 memory request 與 limit 都暫時調到 2Gi（request 不能大於 limit），確認 `VLLMOOMKilled` firing，截圖後還原。
- [ ] **Step 6:** 執行 `make down ENV=dev`，預期 `check-leftovers.sh` 沒有殘留；再執行 `make up ENV=dev`，確認一個指令就能完整重建。
- [ ] **Step 7:** Commit：`feat: deploy vLLM on GKE L4 spot nodes`

### Task 7: 實驗一，比較 max-num-seqs

- [ ] **Step 1:** 暫停擴縮：在 ScaledObject 加上 `autoscaling.keda.sh/paused-replicas: "1"`，確認 replica 為 1。
- [ ] **Step 2:** 對 8、32、128 各做一次：更新 `maxNumSeqs`、等待 rollout、確認啟動 log 的值、先跑一次暖機並捨棄結果，再執行 `run.sh compare <值> <1..3>`。
- [ ] **Step 3: 檢查每次結果。** 請求失敗率為 0；vLLM pod 沒有重啟或換 node；壓測 pod 的 CPU 低於 limit 的 80%。任一項不符就作廢重跑，若是壓測端 CPU 不足則先提高 CPU。
- [ ] **Step 4:** 執行 `summarize.py`，確認 9 次、每次 3 個 stage，共 27 列。表格同時列出 3 次的最小值與最大值。
- [ ] **Step 5:** Prometheus 沒有 PVC，拆環境後資料會消失，所以先匯出 Grafana 截圖到 `results/screenshots/`。
- [ ] **Step 6:** Commit `results/` 的摘要與 `env.json`；`results/raw/` 的大型原始檔列入 `.gitignore`。

### Task 8: 實驗二，擴縮展示

- [ ] **Step 1:** 移除暫停用的 annotation，`maxNumSeqs` 設回 32。把 `scale` workload 的高負載時間設為 Task 6 冷啟動時間的 2 倍以上，且至少 15 分鐘。
- [ ] **Step 2:** 執行 `run.sh scale 32 1`，記錄這些時間點：佇列超過門檻、HPA 變 2、GPU node Ready、第二個 pod Ready、負載結束、replica 回 1、node 回 1。
- [ ] **Step 3: 確認第二個 pod 有收到請求**：查 `vllm:num_requests_running` 的 per-pod 數值。若請求集中在舊 pod，改用 `-j 2` 分兩個壓測 pod、第二個延後啟動再測一次，並把這個現象寫進文章。
- [ ] **Step 4:** 把時間軸寫入 `results/scale-timeline.md`，附看板截圖。若 spot 回收或容量不足導致無法取得第二張 GPU，換時段重試，再不行就改用備援 zone。
- [ ] **Step 5:** 執行 `make down ENV=dev`，確認沒有殘留。
- [ ] **Step 6:** Commit：`docs: add autoscaling experiment results`

### Task 9: README 與文章

- [ ] **Step 1:** 完成 README：架構圖、前置需求、`make up/down` 用法、費用提醒、結果表、已知限制。
- [ ] **Step 2:** 在 `lin121291.github.io` 執行 `npm run new -- project llm-serving-platform-v1`，產生中英兩份草稿。
- [ ] **Step 3: 撰寫文章。** 使用範本既有的三個段落（功能、設計、學到的事），內容包含兩個實驗的表格與時間軸。每個數字都要能對應到 `results/` 的檔案，並註明單價日期，以及成本只計 GPU node。保留 `draft: true`。
- [ ] **Step 4:** 執行 `npm run build`，預期成功。
- [ ] **Step 5:** 交給使用者審閱。移除 `draft: true`、push 與發布由使用者決定。

## 完成標準對照

| Spec 的標準 | 驗證位置 |
|---|---|
| 一個指令建好、一個指令拆掉 | Task 6 Step 6 |
| replica 與 node 都出現 1→2→1 | Task 8 Step 2 |
| 看板指標齊全 | Task 6 Step 4 |
| 兩個告警都觸發過 | Task 3 Step 7、Task 6 Step 5 |
| 文章含 TTFT、ITL 與成本 | Task 9 Step 3 |
