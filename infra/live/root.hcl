# 所有環境共用的設定。帳號與可用區來自 .env，不寫進版控。
locals {
  account_id = get_env("AWS_ACCOUNT_ID")
  zone       = get_env("AWS_ZONE")
  region     = regex("^(.+)[a-z]$", local.zone)[0]

  # EKS 的 control plane 需要兩個可用區
  second_zone = local.zone == "${local.region}a" ? "${local.region}c" : "${local.region}a"

  # GPU node 可使用的可用區。spot 常在單一可用區缺貨，多列幾個較容易開到
  gpu_zones = distinct(compact(concat([local.zone, local.second_zone], split(",", get_env("AWS_EXTRA_GPU_ZONES", "")))))
}

generate "provider" {
  path      = "provider.tf"
  if_exists = "overwrite_terragrunt"
  contents  = <<-EOT
    provider "aws" {
      region = "${local.region}"
      # 登入到其他帳號時直接中止
      allowed_account_ids = ["${local.account_id}"]
    }
  EOT
}

remote_state {
  backend = "s3"

  generate = {
    path      = "backend.tf"
    if_exists = "overwrite_terragrunt"
  }

  config = {
    region         = local.region
    bucket         = "${local.account_id}-llm-tfstate"
    key            = "${path_relative_to_include()}/terraform.tfstate"
    encrypt        = true
    dynamodb_table = "llm-tfstate-lock"
  }
}
