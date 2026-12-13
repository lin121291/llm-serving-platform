# llm-serving-platform

在 GKE L4 spot 上執行 vLLM 的小型 serving 平台：依等待佇列自動擴縮，附看板、告警與壓測。

## 本機快速開始

需要 Docker、kind、helm、helmfile、uv（版本見 `.tool-versions`）。

```bash
make cluster-local
make up
make down
```

叢集設定存在 repo 內的 `.kube/config`，不會更動 `~/.kube/config`。手動操作時先設定：

```bash
export KUBECONFIG=$PWD/.kube/config
```
