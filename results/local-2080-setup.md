# 本機測試的設定檔

[本機實測報告](local-2080-report.md)使用的設定，重做測試時才需要。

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

**Envoy**（把請求平均分給兩份模型）

| 項目 | 設定 |
|---|---|
| 後端發現 | headless Service `vllm-headless`，DNS 每 5 秒更新 |
| 負載平衡 | least request，`selection_method: FULL_SCAN`（每次比較全部 pod，選未完成請求最少的） |
| 逾時 | 關閉 route timeout 與 stream idle timeout |
| 壓測指令 | `BENCH_EXTRA_ARGS="--wait-timeout 14400 -U http://vllm-lb.llm.svc.cluster.local:8000" make bench EXP=scale MNS=32 RUN=1` |
