# llm-serving-platform

在 GKE L4 spot 上執行 vLLM 的小型 serving 平台：依等待佇列自動擴縮，附看板、告警與壓測。

```
llm-d-benchmark ──> Service ──> vLLM pod x1~2（L4 spot node x0~2）
                                  │ /metrics
                 dcgm-exporter ──> Prometheus ──> Grafana / Alertmanager
                                      │
                                    KEDA ──> HPA ──> 調整 vLLM replica
                                                       └─ Pending pod 觸發 GKE 加 node
```

`local` 環境使用 kind 與模擬的 vLLM，不需要 GPU。`dev` 環境使用 GKE，**會產生費用**。

## 本機環境

需要 Docker、kind、helm、helmfile、uv（版本見 `.tool-versions`）。

```bash
make cluster-local
make up
```

刪除：

```bash
make down
```

叢集設定存在 repo 內的 `.kube/config`，不會更動 `~/.kube/config`。手動操作時先設定：

```bash
export KUBECONFIG=$PWD/.kube/config
```

看板（免登入，只能透過 port-forward 連線）：

```bash
kubectl -n monitoring port-forward svc/kps-grafana 3000:80
```

## GKE 環境

另外需要 gcloud（含 `gke-gcloud-auth-plugin`）、terraform、terragrunt，以及 2 張 spot L4 的配額。把 `.env.example` 複製成 `.env` 並填入內容，再確認本機已就緒：

```bash
make preflight
```

```bash
make infra-plan ENV=dev
```

```bash
make up ENV=dev
```

```bash
make down ENV=dev
```

`make down` 最後會檢查是否還有會計費的 VM、磁碟或叢集。Terraform state 的 bucket 會保留。`prod` 只有設定檔，沒有任何指令會套用它。

Prometheus 不使用永久磁碟，拆除環境後歷史資料會一併消失。

### 第二個模型

`MODELS=2` 會多部署 `Qwen/Qwen2.5-1.5B-Instruct`（release `vllm-small`）。擴縮、TTFT 告警與成本都依模型分開計算。dev 的 GPU 配額是 2 張，所以兩個模型各固定 1 個 replica。

```bash
make up MODELS=2
```

### GPU driver

預設由 GKE 安裝 driver。`GPU_DRIVER=operator` 改由 NVIDIA GPU Operator 安裝與升級，步驟見 [docs/gpu-driver.md](docs/gpu-driver.md)。

## 壓測

```bash
make bench-tools
```

```bash
make bench EXP=smoke MNS=2 RUN=1
```

`MNS` 必須與目前部署的 `--max-num-seqs` 相同，否則會中止。原始結果在 `results/raw/`（不進版控），用 `benchmark/summarize.py` 整理成表格。

## 測試

```bash
make test
```

## 已知限制

- OOMKilled 告警只涵蓋主機記憶體，GPU 記憶體不足不會觸發。
- 成本只計 GPU node，不含 system node 與磁碟。
- TTFT 告警門檻是 2 秒，但 vLLM 的 histogram 在 1 到 2.5 秒之間沒有分界，p95 落在這個區間時是內插的估計值，可能誤報。
- 模型每次啟動都重新下載，沒有快取。
