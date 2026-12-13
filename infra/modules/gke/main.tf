locals {
  # check-leftovers.sh 依這個 label 尋找殘留資源
  labels = { project = "llm-serving-platform" }
  scopes = ["https://www.googleapis.com/auth/cloud-platform"]
}

resource "google_service_account" "node" {
  project      = var.project_id
  account_id   = "${var.cluster_name}-node"
  display_name = "GKE nodes of ${var.cluster_name}"
}

resource "google_project_iam_member" "node" {
  project = var.project_id
  role    = "roles/container.defaultNodeServiceAccount"
  member  = "serviceAccount:${google_service_account.node.email}"
}

resource "google_container_cluster" "this" {
  project  = var.project_id
  name     = var.cluster_name
  location = var.zone

  # 用完就拆的環境
  deletion_protection      = false
  remove_default_node_pool = true
  initial_node_count       = 1

  network         = var.network_id
  subnetwork      = var.subnet_id
  networking_mode = "VPC_NATIVE"

  ip_allocation_policy {
    cluster_secondary_range_name  = var.pods_range_name
    services_secondary_range_name = var.services_range_name
  }

  release_channel {
    channel = "REGULAR"
  }

  # 監控由 kube-prometheus-stack 負責。列出 component 也能避免
  # GKE 預設啟用代管的 DCGM，與自行部署的 exporter 重複
  monitoring_config {
    enable_components = ["SYSTEM_COMPONENTS"]

    managed_prometheus {
      enabled = false
    }
  }

  # 暫時的 default pool 也使用專用 service account
  node_config {
    service_account = google_service_account.node.email
    oauth_scopes    = local.scopes
  }

  resource_labels = local.labels

  lifecycle {
    ignore_changes = [node_config]
  }

  depends_on = [google_project_iam_member.node]
}

resource "google_container_node_pool" "system" {
  project    = var.project_id
  name       = "system"
  location   = var.zone
  cluster    = google_container_cluster.this.name
  node_count = 1

  node_config {
    machine_type    = var.system_machine_type
    disk_size_gb    = 50
    disk_type       = "pd-balanced"
    service_account = google_service_account.node.email
    oauth_scopes    = local.scopes
    resource_labels = local.labels
  }
}

resource "google_container_node_pool" "gpu" {
  project            = var.project_id
  name               = "gpu-l4-spot"
  location           = var.zone
  cluster            = google_container_cluster.this.name
  initial_node_count = 0

  autoscaling {
    min_node_count = 0
    max_node_count = var.gpu_max_nodes
  }

  node_config {
    machine_type    = var.gpu_machine_type
    spot            = true
    disk_size_gb    = 100
    disk_type       = "pd-balanced"
    service_account = google_service_account.node.email
    oauth_scopes    = local.scopes
    resource_labels = local.labels

    guest_accelerator {
      type  = "nvidia-l4"
      count = 1

      gpu_driver_installation_config {
        gpu_driver_version = "DEFAULT"
      }
    }

    taint {
      key    = "nvidia.com/gpu"
      value  = "present"
      effect = "NO_SCHEDULE"
    }
  }

  lifecycle {
    ignore_changes = [initial_node_count]
  }
}
