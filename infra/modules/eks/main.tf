locals {
  # check-leftovers.sh 依這個 tag 尋找殘留資源
  tags = { project = "llm-serving-platform" }

  gpu_operator = var.gpu_driver_mode == "operator"
  # Operator 模式下，新 node 要等 driver 裝好才有 GPU，因此保留 1 台，不從 0 擴展
  gpu_min_nodes = local.gpu_operator ? 1 : 0

  service_cidr = "172.20.0.0/16"

  # Cluster Autoscaler 依 accelerator label 判斷 GPU 是否已就緒
  gpu_labels = { "k8s.amazonaws.com/accelerator" = "nvidia" }

  node_policies = toset([
    "AmazonEKSWorkerNodePolicy",
    "AmazonEKS_CNI_Policy",
    "AmazonEC2ContainerRegistryPullOnly",
  ])
}

# ---------- Cluster ----------

resource "aws_iam_role" "cluster" {
  name = "${var.cluster_name}-cluster"
  tags = local.tags

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "eks.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "cluster" {
  role       = aws_iam_role.cluster.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSClusterPolicy"
}

resource "aws_eks_cluster" "this" {
  name     = var.cluster_name
  version  = var.kubernetes_version
  role_arn = aws_iam_role.cluster.arn
  tags     = local.tags

  # 用完就拆的環境
  deletion_protection = false

  vpc_config {
    subnet_ids              = var.subnet_ids
    endpoint_public_access  = true
    endpoint_private_access = true
  }

  kubernetes_network_config {
    service_ipv4_cidr = local.service_cidr
  }

  access_config {
    authentication_mode                         = "API_AND_CONFIG_MAP"
    bootstrap_cluster_creator_admin_permissions = true
  }

  # 標準支援到期後自動升級，不進入每小時貴 6 倍的延伸支援
  upgrade_policy {
    support_type = "STANDARD"
  }

  depends_on = [aws_iam_role_policy_attachment.cluster]
}

# ---------- Node ----------

resource "aws_iam_role" "node" {
  name = "${var.cluster_name}-node"
  tags = local.tags

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "node" {
  for_each = local.node_policies

  role       = aws_iam_role.node.name
  policy_arn = "arn:aws:iam::aws:policy/${each.value}"
}

# Node group 的 tag 不會傳到 VM 與磁碟，所以由 launch template 加上
resource "aws_launch_template" "system" {
  name_prefix = "${var.cluster_name}-system-"
  tags        = local.tags

  block_device_mappings {
    device_name = "/dev/xvda"
    ebs {
      volume_size           = 50
      volume_type           = "gp3"
      delete_on_termination = true
    }
  }

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  dynamic "tag_specifications" {
    for_each = ["instance", "volume"]
    content {
      resource_type = tag_specifications.value
      tags          = merge(local.tags, { Name = "${var.cluster_name}-system" })
    }
  }
}

resource "aws_eks_node_group" "system" {
  cluster_name    = aws_eks_cluster.this.name
  node_group_name = "system"
  node_role_arn   = aws_iam_role.node.arn
  subnet_ids      = [var.node_subnet_id]
  ami_type        = "AL2023_x86_64_STANDARD"
  capacity_type   = "ON_DEMAND"
  instance_types  = [var.system_instance_type]
  tags            = local.tags

  launch_template {
    id      = aws_launch_template.system.id
    version = aws_launch_template.system.latest_version
  }

  scaling_config {
    min_size     = 1
    desired_size = 1
    max_size     = 1
  }

  depends_on = [aws_iam_role_policy_attachment.node]
}

# Operator 的 driver 容器使用 Ubuntu，EKS 沒有代管的 Ubuntu node，需自行指定 image
data "aws_ssm_parameter" "ubuntu" {
  count = local.gpu_operator ? 1 : 0
  name  = "/aws/service/canonical/ubuntu/eks/24.04/${var.kubernetes_version}/stable/current/amd64/hvm/ebs-gp3/ami-id"
}

resource "aws_launch_template" "gpu" {
  name_prefix = "${var.cluster_name}-gpu-"
  tags        = local.tags

  image_id = local.gpu_operator ? nonsensitive(data.aws_ssm_parameter.ubuntu[0].value) : null

  # 自訂 image 時 EKS 不會代為加入叢集，也不會設定 label 與 taint
  user_data = local.gpu_operator ? base64encode(<<-EOT
    #!/bin/bash
    set -euo pipefail
    /etc/eks/bootstrap.sh ${aws_eks_cluster.this.name} \
      --apiserver-endpoint ${aws_eks_cluster.this.endpoint} \
      --b64-cluster-ca ${aws_eks_cluster.this.certificate_authority[0].data} \
      --dns-cluster-ip ${cidrhost(local.service_cidr, 10)} \
      --kubelet-extra-args '--node-labels=${join(",", [for k, v in local.gpu_labels : "${k}=${v}"])} --register-with-taints=nvidia.com/gpu=present:NoSchedule'
  EOT
  ) : null

  block_device_mappings {
    device_name = local.gpu_operator ? "/dev/sda1" : "/dev/xvda"
    ebs {
      volume_size           = 100
      volume_type           = "gp3"
      delete_on_termination = true
    }
  }

  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  dynamic "tag_specifications" {
    for_each = ["instance", "volume"]
    content {
      resource_type = tag_specifications.value
      tags          = merge(local.tags, { Name = "${var.cluster_name}-gpu" })
    }
  }
}

resource "aws_eks_node_group" "gpu" {
  cluster_name    = aws_eks_cluster.this.name
  node_group_name = "gpu-spot"
  node_role_arn   = aws_iam_role.node.arn
  subnet_ids      = var.gpu_subnet_ids
  ami_type        = local.gpu_operator ? "CUSTOM" : "AL2023_x86_64_NVIDIA"
  capacity_type   = "SPOT"
  instance_types  = [var.gpu_instance_type]
  labels          = local.gpu_labels
  tags            = local.tags

  launch_template {
    id      = aws_launch_template.gpu.id
    version = aws_launch_template.gpu.latest_version
  }

  scaling_config {
    min_size     = local.gpu_min_nodes
    desired_size = local.gpu_min_nodes
    max_size     = var.gpu_max_nodes
  }

  taint {
    key    = "nvidia.com/gpu"
    value  = "present"
    effect = "NO_SCHEDULE"
  }

  # 台數由 Cluster Autoscaler 調整
  lifecycle {
    ignore_changes = [scaling_config[0].desired_size]
  }

  depends_on = [aws_iam_role_policy_attachment.node]
}

# ---------- Cluster Autoscaler 的權限 ----------

resource "aws_eks_addon" "pod_identity" {
  cluster_name = aws_eks_cluster.this.name
  addon_name   = "eks-pod-identity-agent"
  tags         = local.tags

  depends_on = [aws_eks_node_group.system]
}

resource "aws_iam_role" "autoscaler" {
  name = "${var.cluster_name}-cluster-autoscaler"
  tags = local.tags

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = ["sts:AssumeRole", "sts:TagSession"]
      Principal = { Service = "pods.eks.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "autoscaler" {
  name = "cluster-autoscaler"
  role = aws_iam_role.autoscaler.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "autoscaling:DescribeAutoScalingGroups",
          "autoscaling:DescribeAutoScalingInstances",
          "autoscaling:DescribeLaunchConfigurations",
          "autoscaling:DescribeScalingActivities",
          "autoscaling:DescribeTags",
          "ec2:DescribeImages",
          "ec2:DescribeInstanceTypes",
          "ec2:DescribeLaunchTemplateVersions",
          "ec2:GetInstanceTypesFromInstanceRequirements",
          "eks:DescribeNodegroup",
        ]
        Resource = "*"
      },
      {
        # 只能調整這個叢集的 node group
        Effect = "Allow"
        Action = [
          "autoscaling:SetDesiredCapacity",
          "autoscaling:TerminateInstanceInAutoScalingGroup",
        ]
        Resource = "*"
        Condition = {
          StringEquals = { "aws:ResourceTag/k8s.io/cluster-autoscaler/${var.cluster_name}" = "owned" }
        }
      },
    ]
  })
}

resource "aws_eks_pod_identity_association" "autoscaler" {
  cluster_name    = aws_eks_cluster.this.name
  namespace       = "kube-system"
  service_account = "cluster-autoscaler"
  role_arn        = aws_iam_role.autoscaler.arn
  tags            = local.tags
}
