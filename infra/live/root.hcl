# 所有環境共用的設定。project 與 zone 來自 .env，不寫進版控。
locals {
  project_id = get_env("GCP_PROJECT")
  zone       = get_env("GCP_ZONE")
  region     = regex("^(.+)-[a-z]$", local.zone)[0]
}

remote_state {
  backend = "gcs"

  generate = {
    path      = "backend.tf"
    if_exists = "overwrite_terragrunt"
  }

  config = {
    project  = local.project_id
    location = local.region
    bucket   = "${local.project_id}-llm-tfstate"
    prefix   = path_relative_to_include()
  }
}
