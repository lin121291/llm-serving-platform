# LLM Serving Platform 第一版設計（垂直切片）

狀態：待確認　日期：2026-12-13

標有「（提案）」的項目是撰寫時代為決定的，尚未經你逐項確認。

## 目的

開源貢獻不容易剛好補到 LLM serving 平台的實作經驗，所以用一個 side project 補齊。第一版先把一條線完整跑通：在 GKE 上跑一個 vLLM 模型，能自動擴縮、有看板、有壓測數字，並寫成一篇文章。

## 目標與完成標準

1. `make up` 建好整個 dev 環境，`make down` 全部拆掉。
2. 壓測時 vLLM 的 replica 與 GPU node 都出現 1→2→1。
3. Grafana 看得到 GPU 使用率、KV cache、等待佇列、TTFT、ITL、cost per token。
4. TTFT 超標與 OOMKilled 兩個告警都實際觸發過一次。
5. github.io 上有一篇 project 類文章，包含各組參數的 TTFT、ITL 與每百萬 output token 成本。

## 不做的事

- 第一版不做：LoRA、MLflow、GitHub Actions、第二個模型、SGLang、speculative decoding、縮到 0、對外 Ingress、實際部署 prod。
- 要避免的結果：GPU 忘了關而持續計費；只有設定檔，沒有實測數字；在文章中寫出沒有量測過的結論。

## 考慮過的做法

| 做法 | 取捨 |
|---|---|
| **A. 垂直切片（已選）** | 很快有能展示的完整成果；LoRA 等加分項要等 v2 |
| B. 先不用 GPU，全部在 kind 完成 | 幾乎不花錢，但沒有真實效能數字 |
| C. 照清單逐項做完 | 涵蓋最廣，但很晚才有完整成果 |

選 A，並借用 B 的模擬器做本機驗證，減少 GPU 開機時間。

## 架構

```
llm-d-benchmark ──> Service ──> vLLM pod x1~2（L4 spot node x0~2）
                                  │ /metrics
                 dcgm-exporter ──> Prometheus ──> Grafana / Alertmanager
                                      │
                                    KEDA ──> HPA ──> 調整 vLLM replica
                                                       └─ Pending pod 觸發 GKE 加 node
```

### Repo 結構（提案）

```
llm-serving-platform/
├── Makefile
├── infra/
│   ├── modules/{network,gke}/        # Terraform modules
│   └── live/{dev,prod}/              # Terragrunt；prod 只有設定，不 apply
├── deploy/
│   ├── helmfile.yaml.gotmpl
│   ├── environments/{local,dev}/     # local = kind + 模擬器
│   └── charts/vllm/                  # 自己寫的小 chart
├── observability/{dashboards,rules}/
├── benchmark/                        # workload 與執行腳本
└── results/                          # 每次壓測的摘要與環境資訊
```

### 基礎設施

- GKE Standard zonal cluster。區域預設 `asia-east1`（提案），zone 設為變數，配額或 spot 不足時可換到 `us-central1`。
- System node pool：`e2-standard-4` x1（提案），放監控、KEDA 和壓測 pod。
- GPU node pool：`g2-standard-4`（1 張 L4），spot，autoscaling 0~2，帶 taint，driver 由 GKE 安裝。
- 自建 VPC。Node 使用外部 IP，不開 Cloud NAT 以節省費用；不開任何對外的服務入口，操作都走 `kubectl port-forward`（提案）。
- Terraform state 放 GCS。`make down` 保留 state bucket，其餘資源全部刪除。

### vLLM

- 模型：`Qwen/Qwen2.5-7B-Instruct-AWQ`（提案），`--max-model-len 8192`。
- 使用自己的小 chart，而不是 `production-stack` 的 chart（提案）：同一份 chart 只換 image 就能跑模擬器或 vLLM，且第一版不需要它的 router 和 LMCache。
- Chart 內容：Deployment、Service、PodMonitor、ScaledObject。
- 要有 startupProbe，容許下載 image 與模型的時間。第一版不做模型快取，實際冷啟動時間要量測並寫進文章。
- 所有 image 與 chart 都固定版本，不用 `latest`。

### 擴縮

- KEDA Prometheus trigger：`sum(vllm:num_requests_waiting)`，限定本服務的 namespace；threshold 5、min 1、max 2。
- 2→1 由 HPA 的 `scaleDown.stabilizationWindowSeconds` 控制，設 300 秒。KEDA 的 `cooldownPeriod` 只在縮到 0 時有作用，所以不用它。
- Node 縮減由 GKE autoscaler 決定，會比 pod 晚。

### 看板與告警

- kube-prometheus-stack 加自行部署的 dcgm-exporter。不啟用 GKE 代管的 DCGM metrics，避免重複收集。
- 指標：`vllm:kv_cache_usage_perc`、`vllm:num_requests_waiting`、`vllm:time_to_first_token_seconds`、`vllm:inter_token_latency_seconds`、`vllm:generation_tokens_total`。實作時以固定版本的 `/metrics` 輸出核對名稱。
- 每百萬 output token 成本 =（GPU node 數 × 每小時單價）÷ 每小時 output token 數 × 1,000,000。單價是設定值，執行前從 GCP 官方價目表填入。只算 GPU node，不含 system node 與磁碟；沒有流量時不顯示。
- 告警：TTFT p95 連續 5 分鐘超過 2 秒（提案，量到基準後再調）；vLLM 容器發生 OOMKilled。
- OOMKilled 只涵蓋主機記憶體。GPU 記憶體不足會表現為 vLLM 程序報錯或重啟，不會觸發這個告警。測試時暫時調低 memory limit 來觸發。

### 壓測

使用 `llm-d-benchmark` 的 run-only 模式（`--endpoint-url`）搭配 `inference-perf`，在叢集內執行。

- 壓測 pod 預設要求 16 CPU、32Gi，放不進 system node，必須調低到約 2 CPU、4Gi，並確認壓測端不是瓶頸。
- 使用 `--no-pvc`，因為預設的 PVC 需要 ReadWriteMany。
- 自訂 workload（提案）：input 平均 512 token、output 平均 128 token。

分成兩個實驗，不混用數字：

1. **參數比較**：用 `autoscaling.keda.sh/paused-replicas: "1"` 固定 1 個 replica，比較 `--max-num-seqs` 為 8、32、128。每組用相同的 workload，先暖機，再跑 3 次。
2. **擴縮展示**：恢復 KEDA，高負載持續時間要超過實測的冷啟動時間，記錄 1→2→1 的時間軸。

每次結果都記錄模型、vLLM 版本、參數、zone、單價與日期。測試中若 spot node 被回收，該次作廢重跑。

## 本機環境

kind 加 `llm-d-inference-sim`，使用同一份 helmfile 的 `local` 環境。用來驗證 chart、PodMonitor、KEDA 擴縮、看板查詢與 TTFT 告警。沒有 DCGM，所以 GPU 面板只能上雲後驗證。第一步要先確認模擬器 image 能在這台 Mac 的架構上執行，且有輸出上述 vLLM 指標。

## 費用控制

- 預算告警設 US$30（提案）。告警只會通知，不會自動停機。
- GPU node 只在驗證與壓測時開著，每次工作結束都執行 `make down`，並確認沒有殘留的 GPU VM 與磁碟。

## 順序

1. 申請 L4 spot 與 GPU 總數配額（各 2），同時進行步驟 2。
2. 本機環境：chart、KEDA、看板、告警。
3. Terragrunt：network、GKE、node pool，驗證建立與拆除。
4. 在 L4 上部署 vLLM，接上 DCGM 與成本面板。
5. 執行兩個實驗。
6. 用 `npm run new -- project <slug>` 寫文章。

若配額沒有核准，步驟 2 與 system node 的部分仍可完成，GPU 部分等待或換區域。

## 需要你操作

GCP 帳單與配額申請、預算告警、GitHub repo 的建立與 push、文章發布。

## 留給實作決定

各元件的確切版本、probe 數值、看板排版、Makefile 的其他指令。
