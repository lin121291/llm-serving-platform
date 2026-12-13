#!/usr/bin/env bash
# 在叢集內對 vLLM 執行一次壓測。
# 用法：CTX=<kube context> benchmark/run.sh <smoke|compare|scale> <max_num_seqs> <run_number>
set -euo pipefail

experiment=$1 max_num_seqs=$2 run_number=$3
: "${CTX:?請設定 CTX，或改用 make bench}"

repo=$(cd "$(dirname "$0")/.." && pwd)
tool=${LLMDBENCH_DIR:-$repo/.tools/llm-d-benchmark}
out=${RESULTS_DIR:-$repo/results/raw}/$experiment/mns$max_num_seqs/run$run_number
workload=$repo/benchmark/workloads/$experiment.yaml.in

die() { echo "$*" >&2; exit 1; }
[ -f "$workload" ] || die "找不到 workload：$workload"
[ -e "$out" ] && die "結果已存在，請換 run number 或先移除：$out"

# 標籤必須與實際部署一致，否則結果會記錯參數
deployment=$(kubectl --context "$CTX" -n llm get deployment vllm -o json)
actual=$(jq -r '.spec.template.spec.containers[0].args | .[index("--max-num-seqs") + 1]' <<<"$deployment")
[ "$actual" = "$max_num_seqs" ] || die "目前部署的 max-num-seqs 是 $actual，不是 $max_num_seqs"

mkdir -p "$out"
jq -n --argjson d "$deployment" \
  --arg experiment "$experiment" --argjson run "$run_number" --argjson mns "$max_num_seqs" \
  --arg zone "${GCP_ZONE:-local}" --arg price "${GPU_NODE_HOURLY_USD:-}" \
  --arg priced "${PRICE_CHECKED_ON:-}" --arg started "$(date -u +%FT%TZ)" '{
    experiment: $experiment, run: $run, max_num_seqs: $mns,
    image: $d.spec.template.spec.containers[0].image,
    args: $d.spec.template.spec.containers[0].args,
    replicas_at_start: $d.spec.replicas,
    zone: $zone, gpu_node_hourly_usd: $price, price_checked_on: $priced, started_at: $started
  }' > "$out/env.json"

# llmdbenchmark 使用 current-context，所以給它一份只含目標叢集的 kubeconfig
kubeconfig=$(mktemp)
trap 'rm -f "$kubeconfig"' EXIT
kubectl config view --context "$CTX" --minify --flatten > "$kubeconfig"

cd "$tool"
PATH="$tool/.venv/bin:$PATH" llmdbenchmark --spec examples/sim --workspace "$out/workspace" \
  run --kubeconfig "$kubeconfig" -p bench --no-pvc \
  --set harness.resources.cpu=2 \
  --set harness.resources.memory=4Gi \
  --set harness.resources.memoryLimit=8Gi \
  --set images.benchmark.tag=v1.0.5 \
  -U http://vllm.llm.svc.cluster.local:8000 \
  -m Qwen/Qwen2.5-7B-Instruct-AWQ \
  -l inference-perf --workload-file-path "$workload" \
  ${BENCH_EXTRA_ARGS:-}
