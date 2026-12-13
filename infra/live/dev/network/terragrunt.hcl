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
  project_id = include.root.locals.project_id
  region     = include.root.locals.region
  name       = local.env.cluster_name
}
