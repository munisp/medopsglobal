mock_provider "digitalocean" {}
variables {
  prefix             = "demo-fixture"
  kubernetes_version = "1.34.1-do.1"
  operator_cidrs     = ["192.0.2.15/32"]
}
run "two_regions" {
  command = plan
  assert {
    condition     = length(digitalocean_kubernetes_cluster.site) == 2 && length(digitalocean_database_firewall.site) == 2 && digitalocean_database_cluster.writer.region != digitalocean_database_replica.recovery.region
    error_message = "Independent regions and restricted data access required"
  }
}
run "deny_open_control_plane" {
  command = plan
  variables { operator_cidrs = ["0.0.0.0/0"] }
  expect_failures = [var.operator_cidrs]
}
run "deny_shared_region" {
  command = plan
  variables { regions = { primary = "nyc3", recovery = "nyc3" } }
  expect_failures = [var.regions]
}
