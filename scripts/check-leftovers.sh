#!/usr/bin/env bash
# 檢查 GCP project 裡是否還有本專案建立、會計費的資源。有殘留時以非 0 結束。
set -euo pipefail
: "${GCP_PROJECT:?請設定 GCP_PROJECT}"

label=labels.project=llm-serving-platform
found=0

check() {
  local kind=$1 output
  shift
  # 查詢失敗時 set -e 會中止，不會被當成沒有殘留
  output=$("$@" --project "$GCP_PROJECT")
  if [ -n "$output" ]; then
    printf '殘留的%s：\n%s\n' "$kind" "$output"
    found=1
  fi
}

check " VM" gcloud compute instances list --filter="$label" --format="value(name,zone)"
check "磁碟" gcloud compute disks list --filter="$label" --format="value(name,zone,sizeGb)"
check "叢集" gcloud container clusters list --filter="resourceLabels.project=llm-serving-platform" --format="value(name,location)"

[ "$found" -eq 0 ] && echo "沒有殘留的 VM、磁碟或叢集"
exit "$found"
