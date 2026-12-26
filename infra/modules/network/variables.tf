variable "name" {
  type        = string
  description = "VPC 的名稱"
}

variable "zones" {
  type        = list(string)
  description = "建立 subnet 的可用區。EKS 至少需要兩個"

  validation {
    condition     = length(distinct(var.zones)) >= 2
    error_message = "EKS 需要至少兩個不同的可用區。"
  }
}
