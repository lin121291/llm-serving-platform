#!/usr/bin/env bash
# 在建立任何計費資源之前，確認本機工具、AWS 登入狀態與 GPU 配額。
set -uo pipefail
problems=0
fail() { echo "$*" >&2; problems=1; }

for tool in aws terraform terragrunt helm helmfile kubectl jq; do
  command -v "$tool" >/dev/null || fail "缺少工具：$tool"
done

[ -n "${AWS_ACCOUNT_ID:-}" ] || fail "請在 .env 設定 AWS_ACCOUNT_ID"
[ -n "${AWS_REGION:-}" ] || fail "請在 .env 設定 AWS_ZONE"

if command -v aws >/dev/null && [ -n "${AWS_REGION:-}" ]; then
  if ! account=$(aws sts get-caller-identity --query Account --output text 2>/dev/null); then
    fail "AWS 尚未登入或憑證無效，請執行：aws configure（使用 SSO 時為 aws sso login）"
  elif [ -n "${AWS_ACCOUNT_ID:-}" ] && [ "$account" != "$AWS_ACCOUNT_ID" ]; then
    fail "目前登入的帳號是 $account，與 .env 的 AWS_ACCOUNT_ID（$AWS_ACCOUNT_ID）不同"
  else
    # L-3819A6DF：All G and VT Spot Instance Requests，單位是 vCPU；每台 g6.xlarge 需要 4
    needed=$((4 * ${GPU_MAX_NODES:-2}))
    quota=$(aws service-quotas get-service-quota --service-code ec2 --quota-code L-3819A6DF \
      --query Quota.Value --output text 2>/dev/null) || quota=
    quota=${quota%%.*}
    case $quota in
      '' | *[!0-9]*) fail "查不到 $AWS_REGION 的 GPU spot 配額" ;;
      *) [ "$quota" -ge "$needed" ] || fail "$AWS_REGION 的 GPU spot 配額是 $quota vCPU，需要 $needed。申請：Service Quotas > EC2 > All G and VT Spot Instance Requests" ;;
    esac
  fi
fi

exit "$problems"
