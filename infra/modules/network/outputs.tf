output "subnet_ids" {
  description = "可用區對應的 subnet ID"
  # 等路由建好才輸出，避免 node 在沒有外部連線時啟動
  value      = { for zone, subnet in aws_subnet.this : zone => subnet.id }
  depends_on = [aws_route_table_association.this]
}
