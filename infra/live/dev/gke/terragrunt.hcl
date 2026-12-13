include "root" {
  path   = find_in_parent_folders("root.hcl")
  expose = true
}

locals {
  env = read_terragrunt_config(find_in_parent_folders("env.hcl")).locals
}

terraform {
  source = "${get_repo_root()}/infra/modules//gke"
}

dependency "network" {
  config_path = "../network"

  # 只在 network 尚未建立時供 validate 與 plan 使用，apply 一定用真實輸出
  mock_outputs = {
    network_id          = "projects/mock/global/networks/mock"
    subnet_id           = "projects/mock/regions/mock/subnetworks/mock"
    pods_range_name     = "pods"
    services_range_name = "services"
  }
  mock_outputs_allowed_terraform_commands = ["init", "validate", "plan"]
}

inputs = {
  project_id          = include.root.locals.project_id
  zone                = include.root.locals.zone
  cluster_name        = local.env.cluster_name
  network_id          = dependency.network.outputs.network_id
  subnet_id           = dependency.network.outputs.subnet_id
  pods_range_name     = dependency.network.outputs.pods_range_name
  services_range_name = dependency.network.outputs.services_range_name
  gpu_driver_mode     = get_env("GPU_DRIVER", "gke")
}
