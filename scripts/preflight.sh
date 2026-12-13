#!/usr/bin/env bash
# 在建立任何計費資源之前，確認本機工具與 GCP 登入狀態。
set -uo pipefail
problems=0

for tool in gcloud gke-gcloud-auth-plugin terraform terragrunt helm helmfile kubectl jq; do
  if ! command -v "$tool" >/dev/null; then
    echo "缺少工具：$tool" >&2
    [ "$tool" = gke-gcloud-auth-plugin ] &&
      echo "  安裝：gcloud components install gke-gcloud-auth-plugin" >&2
    problems=1
  fi
done

if command -v gcloud >/dev/null; then
  # 只確認能否取得 token，不輸出內容
  gcloud auth print-access-token >/dev/null 2>&1 ||
    { echo "gcloud 尚未登入或已過期，請執行：gcloud auth login" >&2; problems=1; }
  gcloud auth application-default print-access-token >/dev/null 2>&1 ||
    { echo "Terraform 使用的憑證無效，請執行：gcloud auth application-default login" >&2; problems=1; }
fi

exit "$problems"
