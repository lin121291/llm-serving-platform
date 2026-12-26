# 自己管理 GPU 驅動程式

預設使用 AWS 內建的 GPU 驅動程式。要自己決定驅動版本時，改用 NVIDIA GPU Operator。這個模式的設定已通過離線檢查。

| | 預設 | GPU Operator |
|---|---|---|
| 設定 | `GPU_DRIVER=aws` | `GPU_DRIVER=operator` |
| 作業系統 | Amazon Linux 2023 | Ubuntu 24.04 |
| 驅動程式 | AWS 已裝好 | 開機後自動安裝 |
| GPU 機器最少台數 | 0 | 1 |

切換時會重建 GPU 機器。以下指令會產生費用，執行前先設定：

```bash
export KUBECONFIG=$PWD/.kube/config
```

## 安裝

```bash
make up ENV=dev GPU_DRIVER=operator
```

查看驅動版本：

```bash
kubectl -n gpu-operator exec ds/nvidia-driver-daemonset -- nvidia-smi --query-gpu=name,driver_version --format=csv
```

查看每台機器可用的 GPU 數：

```bash
kubectl get nodes -l nvidia.com/gpu.present=true -o custom-columns=NODE:.metadata.name,GPU:.status.allocatable.nvidia\.com/gpu
```

## 升級

一次升級一台。只有一台 GPU 機器時，服務會中斷。

```bash
make up ENV=dev GPU_DRIVER=operator GPU_DRIVER_VERSION=595.91.07
```

查看進度，完成時會顯示 `upgrade-done`：

```bash
kubectl get nodes -l nvidia.com/gpu.present=true -L nvidia.com/gpu-driver-upgrade-state -w
```

## 升級失敗

顯示 `upgrade-failed` 時，先看 `gpu-operator` 裡驅動程式的 log，排除原因後重試：

```bash
kubectl label node <node-name> nvidia.com/gpu-driver-upgrade-state=upgrade-required --overwrite
```

退回舊版：用原本的版本號再執行一次 `make up`。

## 參考

- [NVIDIA GPU Operator with Amazon EKS](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/amazon-eks.html)
- [GPU driver upgrades](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/gpu-driver-upgrades.html)
