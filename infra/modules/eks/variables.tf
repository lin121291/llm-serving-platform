variable "cluster_name" {
  type = string
}

variable "kubernetes_version" {
  type    = string
  default = "1.37"
}

variable "subnet_ids" {
  type        = list(string)
  description = "Control plane 使用的 subnet，至少跨兩個可用區"
}

variable "node_subnet_id" {
  type        = string
  description = "System node 所在的 subnet"
}

variable "gpu_subnet_ids" {
  type        = list(string)
  description = "GPU node 可使用的 subnet。跨越多個可用區可降低 spot 缺貨的機率"
}

variable "system_instance_type" {
  type    = string
  default = "m6i.xlarge"
}

variable "gpu_instance_type" {
  type    = string
  default = "g6.xlarge"
}

variable "gpu_max_nodes" {
  type    = number
  default = 2
}

variable "gpu_driver_mode" {
  type        = string
  default     = "aws"
  description = "aws：使用內建 driver 的 AL2023 image。operator：由 NVIDIA GPU Operator 安裝與升級"

  validation {
    condition     = contains(["aws", "operator"], var.gpu_driver_mode)
    error_message = "gpu_driver_mode 只能是 aws 或 operator。"
  }
}
