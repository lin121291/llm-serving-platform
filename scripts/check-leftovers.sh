#!/usr/bin/env bash
# 檢查 AWS 區域裡是否還有本專案建立、會計費的資源。有殘留時以非 0 結束。
set -euo pipefail
: "${AWS_REGION:?請設定 AWS_REGION，或改用 make down}"

tag=Name=tag:project,Values=llm-serving-platform
found=0

check() {
  local kind=$1 output
  shift
  # 查詢失敗時 set -e 會中止，不會被當成沒有殘留
  output=$("$@" --region "$AWS_REGION" --output text)
  if [ -n "$output" ]; then
    printf '殘留的%s：\n%s\n' "$kind" "$output"
    found=1
  fi
}

check " VM" aws ec2 describe-instances \
  --filters "$tag" Name=instance-state-name,Values=pending,running,stopping,stopped \
  --query 'Reservations[].Instances[].[InstanceId,InstanceType,State.Name]'
check "磁碟" aws ec2 describe-volumes --filters "$tag" --query 'Volumes[].[VolumeId,Size,State]'
check "叢集" aws eks list-clusters --query "clusters[?starts_with(@, 'llm-')]"

[ "$found" -eq 0 ] && echo "沒有殘留的 VM、磁碟或叢集"
exit "$found"
