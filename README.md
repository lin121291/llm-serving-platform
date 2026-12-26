# llm-serving-platform

在 AWS 上跑語言模型的小平台：排隊的請求變多時自動加開模型和機器，並附監控看板、告警與壓力測試。

```
壓力測試 ──> 模型服務（1~2 份，每份一張 GPU）
                 │
               監控 ──> 看板、告警
                 │
               排隊變多 ──> 多開一份模型 ──> 多開一台 GPU 機器
```

| 用途 | 工具 |
|---|---|
| 模型服務 | vLLM |
| 機器與叢集 | AWS EKS、Terraform、Terragrunt |
| 自動擴縮 | KEDA、Cluster Autoscaler |
| 監控 | Prometheus、Grafana |
| 壓力測試 | llm-d-benchmark |

## 實測結果

模型為 Qwen2.5-7B，單張 GPU，同時 128 個請求：

| GPU | 每秒 token 數 | 等第一個字 | 報告 |
|---|---|---|---|
| AWS T4 | 228 | 2.2 秒 | [AWS 實測報告](results/eks-t4-report.md) |
| 本機 RTX 2080 SUPER | 302 | 46 秒 | [本機實測報告](results/local-2080-report.md) |

## 在自己的電腦上跑

使用模擬的模型，不需要 GPU，也不花錢。需要 Docker、kind、helm、helmfile、uv（版本見 `.tool-versions`）。

```bash
make cluster-local
make up
```

打開看板（http://localhost:3000，不用登入）：

```bash
export KUBECONFIG=$PWD/.kube/config
kubectl -n monitoring port-forward svc/kps-grafana 3000:80
```

刪除：

```bash
make down
```

## 在 AWS 上跑

**會產生費用。** 另外需要 aws CLI、terraform、terragrunt、jq。

1. 把 `.env.example` 複製成 `.env` 並填好。
2. 向 AWS 申請 GPU 配額「All G and VT Spot Instance Requests」。一台 GPU 機器要 4，兩台要 8。只夠一台時，在 `.env` 設 `GPU_MAX_NODES=1`。
3. 檢查工具、登入狀態和配額：

```bash
make preflight
```

4. 建立環境：

```bash
make up ENV=dev
```

5. 用完刪除，最後會檢查有沒有還在計費的機器：

```bash
make down ENV=dev
```

刪除後會留下一個 S3 bucket 和一個 DynamoDB table，用來記錄 Terraform 的狀態。監控的歷史資料會一併刪除。

預設的 GPU 是 L4。缺貨時在 `.env` 設 `GPU_INSTANCE_TYPE=g4dn.xlarge` 改用 T4。

## 其他功能

同時跑第二個模型（Qwen2.5-1.5B）：

```bash
make up MODELS=2
```

自己管理 GPU 驅動程式的版本：見 [docs/gpu-driver.md](docs/gpu-driver.md)。

## 壓力測試

```bash
make bench-tools
make bench EXP=smoke MNS=2 RUN=1
```

`MNS` 是同時處理上限，要和目前部署的設定相同。結果存在 `results/raw/`。

## 執行測試

```bash
make test
```

## 限制

- 記憶體不足的告警只看主機記憶體，不含 GPU 顯存。
- 看板上的成本只算 GPU 機器。
- 等待時間的告警在 1 到 2.5 秒之間是估計值，可能誤報。
- 模型每次啟動都會重新下載。

最初的設計文件在 [docs/superpowers/](docs/superpowers/)，當時使用的是 GCP。
