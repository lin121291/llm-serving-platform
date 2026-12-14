# 本機 RTX 2080 SUPER × 2 實測報告

測試期間：2026-12-13 ~ 2026-12-14（時間皆為 UTC）

## 摘要

| 項目 | 結果 |
|---|---|
| Qwen2.5-7B-Instruct-AWQ 在 2080 SUPER 上執行 | 可執行，需手動指定 KV cache 大小 |
| max-num-seqs 比較（8 / 32 / 128，各 3 次） | 完成 |
| 擴縮 1→2→1 | 完成；透過 Envoy 分流後兩個 replica 都處理請求，合計吞吐量 335 tok/s（單一 replica 307 tok/s） |
| TTFT 告警 | 已觸發，送達 Alertmanager |
| OOMKilled 告警 | 已觸發，送達 Alertmanager |
| 看板 GPU 使用率面板 | 指標名稱錯誤，已修正 |

## 測試環境

| 項目 | 值 |
|---|---|
| GPU | 2 × RTX 2080 SUPER（8GB，compute capability 7.5） |
| Driver / CUDA | 610.43.02 / 13.3 |
| 主機 | RHEL 9.8，62GB RAM |
| 叢集 | kind 0.31.0，單一 node |
| 模型 | `Qwen/Qwen2.5-7B-Instruct-AWQ`（revision `b2503754`），`--max-model-len 8192` |
| vLLM | `vllm/vllm-openai:v0.35.0` |
| 監控與擴縮 | kube-prometheus-stack 96.2.1、KEDA 2.21.1、dcgm-exporter 4.10.0 |
| GPU 接入 | nvidia-device-plugin 0.20.2（CDI 模式） |
| 壓測 | llm-d-benchmark v1.0.5（inference-perf） |
| helm / helmfile | 3.14.2 / 0.168.0 |

vLLM 在 8GB 顯存上額外使用的參數：

| 參數 | 值 | 原因 |
|---|---|---|
| `--kv-cache-memory` | 750000000 | 自動估算時 KV cache 為 0 block，無法啟動 |
| `--max-num-batched-tokens` | 1024 | 降低 activation 佔用的顯存 |

模型佔顯存 5.28 GiB，KV cache 容量為 13,056 token。

## 實驗一：max-num-seqs 比較

**方法**

- 固定 1 個 replica（KEDA `paused-replicas: "1"`），只使用 GPU 0。
- 每組 max-num-seqs 先暖機一次，再正式執行 3 次。
- Workload：input 平均 512 token、output 平均 128 token，依序以並行 8、32、128 送出，共 2080 個請求。

**結果**（3 次的中位數，括號內為最小值–最大值）

| max-num-seqs | 並行數 | Output tokens/s | TTFT p50 (s) | TTFT p95 (s) | TPOT 平均 (ms) | ITL p95 (ms) |
|---|---|---|---|---|---|---|
| 8 | 8 | 254.5 (239.8–257.3) | 0.27 (0.26–0.29) | 1.05 (0.90–1.05) | 27.2 (26.9–28.7) | 56.4 (51.7–56.8) |
| 8 | 32 | 255.8 (249.9–264.2) | 12.58 (12.26–12.79) | 13.63 (13.47–13.97) | 34.0 (29.0–35.0) | 92.8 (91.9–93.6) |
| 8 | 128 | 253.2 (252.0–254.9) | 61.81 (60.62–62.30) | 63.95 (63.22–64.52) | 33.8 (31.7–34.0) | 113.1 (110.1–115.4) |
| 32 | 8 | 241.1 (233.2–243.2) | 0.28 (0.28–0.31) | 0.93 (0.85–1.01) | 34.1 (30.3–37.7) | 60.0 (52.4–64.3) |
| 32 | 32 | 297.1 (291.8–301.7) | 5.21 (5.10–5.28) | 6.75 (6.69–6.88) | 76.1 (73.1–76.7) | 324.0 (318.0–329.1) |
| 32 | 128 | 304.3 (302.6–308.6) | 47.02 (46.01–47.13) | 49.79 (47.80–49.85) | 74.7 (72.8–75.3) | 315.0 (312.7–324.0) |
| 128 | 8 | 249.5 (235.9–256.1) | 0.28 (0.26–0.28) | 1.08 (1.03–1.26) | 34.2 (31.4–37.6) | 60.0 (52.3–72.8) |
| 128 | 32 | 304.2 (303.6–310.1) | 5.21 (5.17–5.25) | 6.74 (6.70–7.01) | 71.7 (66.6–79.0) | 320.4 (312.0–323.8) |
| 128 | 128 | 302.4 (300.3–303.5) | 45.74 (45.61–46.05) | 47.78 (47.54–49.08) | 74.8 (70.2–81.5) | 320.3 (319.8–320.5) |

**執行期間的 vLLM 與 GPU 指標**（Prometheus）

| max-num-seqs | 同時執行數上限 | KV cache 使用率（最大 / 平均） | 每次 preemption 數 | GPU 0 最高溫 | GPU 0 平均功耗 |
|---|---|---|---|---|---|
| 8 | 8 | 43–45% / 32–33% | 0 | 87–88°C | 146–158 W |
| 32 | 24 | 100% / 78–80% | 366–393 | 88°C | 143–151 W |
| 128 | 23–24 | 100% / 78–79% | 376–397 | 87°C | 154–159 W |

- max-num-seqs 32 與 128 實際同時執行的請求數都只到 23–24 個，由 KV cache 容量決定。
- 換算成 GPU 時數，每百萬 output token 約需 0.91 GPU 小時（約 304 tok/s）到 1.09 GPU 小時（約 254 tok/s）。

**數據核對**

比對壓測端（inference-perf）與 vLLM 本身回報的計數：

| max-num-seqs | 執行 | 壓測端請求數 | 壓測端失敗數 | vLLM 完成數 | 壓測端 output token | vLLM 生成 token |
|---|---|---|---|---|---|---|
| 8 | 1 | 2080 | 0 | 2116 | 271,579 | 270,799 |
| 8 | 2 | 2080 | 0 | 2101 | 271,738 | 268,806 |
| 8 | 3 | 2080 | 0 | 2118 | 271,691 | 269,993 |
| 32 | 1 | 2080 | 0 | 2127 | 273,055 | 272,332 |
| 32 | 2 | 2080 | 0 | 2106 | 272,062 | 270,267 |
| 32 | 3 | 2080 | 0 | 2117 | 272,516 | 268,544 |
| 128 | 1 | 2080 | 0 | 2107 | 269,972 | 268,591 |
| 128 | 2 | 2080 | 0 | 2096 | 268,108 | 267,906 |
| 128 | 3 | 2080 | 0 | 2107 | 269,321 | 268,684 |

兩邊的 token 數相差在 1.5% 以內。vLLM 完成數多於 2080，原因有二：Prometheus `increase()` 在區間邊界會外插，以及區間含有暖機請求。

## 實驗二：擴縮

**設定**

- max-num-seqs 32。
- KEDA：threshold 5、min 1、max 2、縮容 stabilization 300 秒。
- Workload：`scale`（並行 128）。
- 取樣間隔 15 秒。

**流量分配**

壓測端（inference-perf 0.7.1）在開始時建立 128 條 HTTP 長連線並持續重複使用，沒有關閉連線重用的選項。

直接連 vLLM 的 Service 時，kube-proxy 只在建立連線時選擇 pod。node 上的 conntrack 顯示 128 條連線全部轉送到第 1 個 pod，擴容出的 pod 收到 0 個壓測請求。

因此在壓測端與 vLLM 之間加入 Envoy（v1.39.6），改為每個請求各自選擇 pod：

| 項目 | 設定 |
|---|---|
| 後端發現 | headless Service `vllm-headless`，DNS 每 5 秒更新 |
| 負載平衡 | least request，`selection_method: FULL_SCAN`（每次比較全部 pod，選未完成請求最少的） |
| 逾時 | 關閉 route timeout 與 stream idle timeout |
| 壓測指令 | `BENCH_EXTRA_ARGS="--wait-timeout 14400 -U http://vllm-lb.llm.svc.cluster.local:8000" make bench EXP=scale MNS=32 RUN=1` |

**時間軸**（2026-12-14）

| 時間 | 事件 | 等待請求數 |
|---|---|---|
| 14:07:21 | 開始壓測，1 個 replica | 0 |
| 14:09:54 | HPA desired 變為 2，新 pod 建立 | 107 |
| 14:14:13 | 第 2 個 replica ready（4 分 19 秒） | 107 |
| 14:15:30 | 兩個 pod 的未完成請求數趨於相同 | 86 |
| 14:25:42 | 停止壓測（GPU 1 達 95°C） | 0 |
| 14:31:01 | 縮回 1 個 replica（停止後 5 分 19 秒） | 0 |

壓測在 GPU 1 達到 95°C 時停止（降頻門檻 97°C、關機門檻 100°C），沒有跑完 `scale` workload 的 20,000 個請求，因此沒有產生 inference-perf 報告。以下數據來自 vLLM 的 Prometheus 指標。

**單一 replica 與兩個 replica 的比較**

| 階段 | Pod | 每個 pod 的未完成請求 | Output tokens/s | TTFT p95 | ITL p95 | 端到端 p50 |
|---|---|---|---|---|---|---|
| 1 個 replica（14:10–14:14） | GPU 0 | 約 127 | 307 | 78 s | 0.32 s | 54 s |
| 2 個 replica（14:16–14:25） | GPU 0 | 約 62 | 295 | 36 s | 0.33 s | 26 s |
| 2 個 replica（14:16–14:25） | GPU 1 | 約 63 | 40 | ≥ 156 s | ≥ 2.5 s | 178 s |
| 2 個 replica 合計 | — | 約 125 | 335 | — | — | — |

GPU 1 的 TTFT 與 ITL 落在 vLLM histogram 的最高區間，表中數值為下限。

兩個 replica 期間，9 分鐘內 GPU 0 完成 1,240 個請求，GPU 1 完成 166 個。

GPU 1 在第 2 個 replica ready 後的第 1 分鐘有 205 tok/s，約 2 分鐘後溫度到 88°C、時脈降到 300 MHz，之後維持在 27–45 tok/s。兩張卡同時滿載時，GPU 1 的溫度持續上升到 95°C；單獨負載時最高為 89°C。

**負載平衡方式的比較**

同一個 workload、同樣兩個 replica，三種連線方式在穩定期的負載：

| 連線方式 | GPU 0 的 pod（執行 / 等待） | GPU 1 的 pod（執行 / 等待） | 合計 tokens/s |
|---|---|---|---|
| Service（L4） | 19–22 / 105–117 | 0 / 0 | 約 300 |
| Envoy least request（預設 P2C） | 3–4 / 0 | 21–22 / 101–104 | 186–191 |
| Envoy least request（FULL_SCAN） | 20–22 / 41–44 | 19–22 / 40–44 | 315–350 |

P2C 每次隨機抽 2 個 pod 再選負載較低的。只有 2 個 pod 時，有 1/4 的機率兩次抽到同一個，處理較慢的 GPU 1 仍持續收到新請求，最後佔住大部分並行名額。

## 告警

| 告警 | 觸發方式 | 進入 pending | 送達 Alertmanager |
|---|---|---|---|
| VLLMHighTTFT | 實驗一的高並行階段 | 19:41:41 | 19:46:41 |
| VLLMOOMKilled | 把 memory limit 暫時改為 2Gi；容器於 13:02:03 OOMKilled（exit 137） | — | 13:02:41 |

兩個告警的 summary 都正確帶出 job 或 pod 名稱。OOMKilled 測試結束後，limit 已恢復為 12Gi。

## GPU 溫度與時脈

持續負載下兩張卡的狀態：

| 指標 | GPU 0 | GPU 1 |
|---|---|---|
| 溫度 | 87–88°C | 87–89°C（兩張同時滿載時 95°C） |
| SM 時脈 | 1650–1700 MHz（最高 1935 MHz） | 300 MHz |
| 功耗 | 150–170 W | 約 72 W |
| nvidia-smi 降頻原因 | — | SW Thermal Slowdown |
| max-num-seqs 8、8 個並行時的生成速度 | 約 255 tok/s | 約 60 tok/s |
| 閒置溫度 | 34°C | 39°C |

實驗一的數據都在 GPU 0 上量測，反映的是 GPU 0 降到約 1650 MHz 時的效能。

## 冷啟動

| 項目 | 時間 |
|---|---|
| pod 建立到 ready | 240–251 秒（GPU 0 共 5 次）；GPU 1 上 259 秒 |
| 其中：下載與載入模型 | 約 112 秒 |
| 其中：engine 初始化 | 約 47 秒 |

vLLM image 已預先載入叢集，以上時間不含下載 image。

## 發現的問題

| # | 問題 | 狀態 |
|---|---|---|
| 1 | 看板「GPU 使用率」查詢 `DCGM_FI_DEV_GPU_UTIL`，dcgm-exporter 4.10.0 實際輸出 `DCGM_FI_DEV_GPU_UTIL_RATIO`（0–1）與小寫的 `hostname` label，面板沒有資料 | 已修正，未 commit |
| 2 | 壓測端使用長連線，直接連 Service 時擴容出的 replica 收不到壓測流量 | 測試時以 Envoy 分流（未加入 repo） |
| 3 | chart 設定 `maxUnavailable: 1`，在 helm 3.14 下 `--wait` 不等 vLLM ready 就返回 | 未處理 |
| 4 | 在 8GB 顯存上需另外設定 KV cache 參數，dev 的 values 無法直接使用 | 未處理（本機設定見附錄） |

問題 1 的修改：

- [observability/dashboards/llm.json](../observability/dashboards/llm.json)：指標改為 `DCGM_FI_DEV_GPU_UTIL_RATIO`，單位改為 `percentunit`，legend 改為 `{{hostname}} GPU {{gpu}}`。
- [tests/test_observability_chart.py](../tests/test_observability_chart.py)：改為檢查新的指標名稱。

修改後 `make test` 全部通過（pytest 60 項、promtool 規則測試）。

## 未涵蓋的項目

| 項目 | 原因 |
|---|---|
| `scale` workload 的完整執行（20,000 個請求）與 inference-perf 報告 | GPU 1 達 95°C 時停止 |
| 成本指標與成本面板 | 本機每小時單價為 0，不產生數值 |
| 看板 GPU 使用率以外的 7 個面板 | 未逐一檢查 |
| 第二個模型（`MODELS=2`） | 未測試 |
| helm 4 的 `--wait` 行為 | 機器上只有 helm 3 |

## 測試後清理

測試結束後已移除下列項目：

| 項目 | 處理 |
|---|---|
| kind 叢集 `llm-local`（含 vLLM、Envoy、監控元件）與 docker network `kind` | 已刪除 |
| repo 內的 `.kube/config` | 已刪除 |
| Docker image `vllm/vllm-openai:v0.35.0`、`ubuntu:24.04`、`prom/prometheus:v3.17.0`、`kindest/node` | 已刪除 |
| `~/.cache/huggingface` 中的 Qwen2.5-7B-Instruct-AWQ（約 5GB） | 已刪除；原有的 Qwen2.5-1.5B-Instruct 保留 |
| helm repo `nvdp`、`nvidia-dcgm` | 已移除 |
| port-forward 與監看程序 | 已停止 |

保留的項目：`results/raw/`（原始數據）、`results/raw/config/`（kind、vLLM、dcgm-exporter、Envoy 設定與測試腳本），以及問題 1 對 repo 的修改。

測試期間沒有修改 Docker、containerd、driver 或系統設定。清理後兩張 GPU 都沒有任何程序佔用；RKE2 叢集與 agenthub-rke2 虛擬機維持測試前的狀態。

## 附錄：重現設定

**kind 叢集**：kind node 唯讀掛載主機根目錄，以取得 driver 函式庫。

```yaml
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
  - role: control-plane
    extraMounts:
      - hostPath: /
        containerPath: /nvhost
        readOnly: true
```

**device plugin**

```bash
helm upgrade --install nvdp nvdp/nvidia-device-plugin --version 0.20.2 \
  -n nvidia-device-plugin --create-namespace \
  --set deviceListStrategy=cdi-cri --set nvidiaDriverRoot=/nvhost \
  --set cdi.nvidiaHookPath=/nvhost/usr/bin/nvidia-cdi-hook \
  --set securityContext.privileged=true
kubectl label node llm-local-control-plane nvidia.com/gpu.present=true
```

**vLLM 映像**：`kind load docker-image` 無法匯入這個多平台映像，改用以下方式。

```bash
docker save vllm/vllm-openai:v0.35.0 --platform linux/amd64 \
  | docker exec -i llm-local-control-plane \
    ctr -n k8s.io images import --platform linux/amd64 --digests --snapshotter overlayfs -
```

**vLLM values**

```yaml
image: {repository: vllm/vllm-openai, tag: v0.35.0}
args:
  - Qwen/Qwen2.5-7B-Instruct-AWQ
  - --revision
  - b25037543e9394b818fdfca67ab2a00ecc7dd641
  - --max-model-len
  - "8192"
  - --kv-cache-memory
  - "750000000"
  - --max-num-batched-tokens
  - "1024"
maxNumSeqs: 32
resources:
  requests: {cpu: "2", memory: 10Gi, nvidia.com/gpu: 1}
  limits: {memory: 12Gi, nvidia.com/gpu: 1}
shmSize: 2Gi
startupFailureThreshold: 120
```

**dcgm-exporter values**：只掛入 NVML，不申請 GPU。

```yaml
extraHostVolumes:
  - name: nvml
    hostPath: /nvhost/usr/lib64/libnvidia-ml.so.610.43.02
extraVolumeMounts:
  - name: nvml
    mountPath: /usr/local/nvidia/lib64/libnvidia-ml.so.1
    readOnly: true
extraEnv:
  - name: LD_LIBRARY_PATH
    value: /usr/local/nvidia/lib64
securityContext:
  privileged: true
  runAsNonRoot: false
  runAsUser: 0
  capabilities: null
  allowPrivilegeEscalation: true
serviceMonitor: {interval: 15s, scrapeTimeout: 10s}
```

**產生比較表**

```bash
uv run python benchmark/summarize.py results/raw/compare --hourly-usd 0
```

原始結果在 `results/raw/compare/mns{8,32,128}/run{1,2,3}/`；擴縮實驗的取樣資料與 Envoy 設定在 `results/raw/scale/samples/`。兩者都不進版控。
