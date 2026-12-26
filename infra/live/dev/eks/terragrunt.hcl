include "root" {
  path   = find_in_parent_folders("root.hcl")
  expose = true
}

locals {
  env = read_terragrunt_config(find_in_parent_folders("env.hcl")).locals
}

terraform {
  source = "${get_repo_root()}/infra/modules//eks"
}

dependency "network" {
  config_path = "../network"

  # 只在 network 尚未建立時供 validate 與 plan 使用，apply 一定用真實輸出
  mock_outputs = {
    subnet_ids = { for i, zone in include.root.locals.gpu_zones : zone => format("subnet-%017d", i) }
  }
  mock_outputs_allowed_terraform_commands = ["init", "validate", "plan"]
}

inputs = {
  cluster_name      = local.env.cluster_name
  subnet_ids        = [for zone in [include.root.locals.second_zone, include.root.locals.zone] : dependency.network.outputs.subnet_ids[zone]]
  gpu_subnet_ids    = values(dependency.network.outputs.subnet_ids)
  node_subnet_id    = dependency.network.outputs.subnet_ids[include.root.locals.zone]
  gpu_instance_type = get_env("GPU_INSTANCE_TYPE", "g6.xlarge")
  gpu_max_nodes     = tonumber(get_env("GPU_MAX_NODES", "2"))
  gpu_driver_mode   = get_env("GPU_DRIVER", "aws")
}
