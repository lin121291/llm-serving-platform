# 用 GPU Operator 管理 driver

> 狀態：設定已通過離線檢查，**尚未在 GKE 上實際執行**。執行後請補上實測結果。

| | `GPU_DRIVER=gke`（預設） | `GPU_DRIVER=operator` |
|---|---|---|
| Node image | COS | Ubuntu（driver 容器不支援 COS） |
| 安裝 driver | GKE | GPU Operator |
| Device plugin | GKE 內建 | GPU Operator |
| dcgm-exporter | 獨立的 release | GPU Operator 內建 |
| GPU node 最少台數 | 0 | 1（新 node 要等 driver 裝好才有 GPU） |

切換模式會重建 GPU node pool。下列指令會產生費用，都需要先設定 `KUBECONFIG=$PWD/.kube/config`。

## 安裝

```bash
make up ENV=dev GPU_DRIVER=operator
```

確認 driver 版本與 node 可用的 GPU 數：

```bash
kubectl -n gpu-operator exec ds/nvidia-driver-daemonset -- nvidia-smi --query-gpu=name,driver_version --format=csv
```

```bash
kubectl get nodes -l nvidia.com/gpu.present=true -o custom-columns=NODE:.metadata.name,GPU:.status.allocatable.nvidia\.com/gpu
```

## 升級

從預設的 580.196.11 升到 595.91.07。Operator 一次升級一台：cordon、刪除 GPU pod、重裝 driver、驗證、uncordon。只有一台 GPU node 時，服務會中斷。

```bash
make up ENV=dev GPU_DRIVER=operator GPU_DRIVER_VERSION=595.91.07
```

另開一個 terminal 觀察每台 node 的升級狀態，最後應為 `upgrade-done`：

```bash
kubectl get nodes -l nvidia.com/gpu.present=true -L nvidia.com/gpu-driver-upgrade-state -w
```

要記錄的項目：升級前後的 `nvidia-smi` 版本、各狀態的時間、vLLM 中斷多久。

## 失敗時

狀態停在 `upgrade-failed` 時，先看 driver pod 的 log，排除原因後重試：

```bash
kubectl label node <node-name> nvidia.com/gpu-driver-upgrade-state=upgrade-required --overwrite
```

退回舊版：用原本的 `GPU_DRIVER_VERSION` 再執行一次 `make up`。

## 參考

- [NVIDIA GPU Operator on GKE](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/google-gke.html)
- [GPU driver upgrades](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/gpu-driver-upgrades.html)
