variable "project_id" {
  type = string
}

variable "zone" {
  type        = string
  description = "Cluster 與 node 所在的 zone，需提供 L4"
}

variable "cluster_name" {
  type = string
}

variable "network_id" {
  type = string
}

variable "subnet_id" {
  type = string
}

variable "pods_range_name" {
  type = string
}

variable "services_range_name" {
  type = string
}

variable "system_machine_type" {
  type    = string
  default = "e2-standard-4"
}

variable "gpu_machine_type" {
  type    = string
  default = "g2-standard-4"
}

variable "gpu_max_nodes" {
  type    = number
  default = 2
}

variable "gpu_driver_mode" {
  type        = string
  default     = "gke"
  description = "gke：由 GKE 安裝 driver。operator：由 NVIDIA GPU Operator 安裝與升級"

  validation {
    condition     = contains(["gke", "operator"], var.gpu_driver_mode)
    error_message = "gpu_driver_mode 只能是 gke 或 operator。"
  }
}
