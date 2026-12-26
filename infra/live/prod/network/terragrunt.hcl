include "root" {
  path   = find_in_parent_folders("root.hcl")
  expose = true
}

locals {
  env = read_terragrunt_config(find_in_parent_folders("env.hcl")).locals
}

terraform {
  source = "${get_repo_root()}/infra/modules//network"
}

inputs = {
  name  = local.env.cluster_name
  zones = include.root.locals.gpu_zones
}
