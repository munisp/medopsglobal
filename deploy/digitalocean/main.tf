# Separate encrypted remote state per environment. Set DIGITALOCEAN_TOKEN in the runner.
variable "prefix" {
  type = string
  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,19}$", var.prefix))
    error_message = "Choose a short non-identifying lowercase resource prefix."
  }
}
variable "kubernetes_version" {
  type = string
  validation {
    condition     = can(regex("^1\\.[0-9]+\\.[0-9]+-do\\.[0-9]+$", var.kubernetes_version))
    error_message = "Select a pinned DOKS release supported in both regions."
  }
}
variable "operator_cidrs" {
  type = set(string)
  validation {
    condition     = length(var.operator_cidrs) > 0 && alltrue([for c in var.operator_cidrs : can(cidrnetmask(c)) && try(tonumber(split("/", c)[1]) >= 24, false)])
    error_message = "Provide restricted operator IPv4 CIDRs of /24 or smaller."
  }
}
variable "regions" {
  type    = object({ primary = string, recovery = string })
  default = { primary = "nyc3", recovery = "atl1" }
  validation {
    condition     = var.regions.primary != var.regions.recovery
    error_message = "Use distinct regions."
  }
}
variable "worker_size" {
  type    = string
  default = "s-4vcpu-8gb"
}
variable "database_size" {
  type    = string
  default = "db-s-2vcpu-4gb"
}
locals {
  sites = { primary = "10.80.0.0/20", recovery = "10.81.0.0/20" }
}
resource "digitalocean_vpc" "site" {
  for_each = local.sites
  name     = "${var.prefix}-${each.key}"
  region   = var.regions[each.key]
  ip_range = each.value
}
resource "digitalocean_kubernetes_cluster" "site" {
  for_each      = local.sites
  name          = "${var.prefix}-${each.key}"
  region        = var.regions[each.key]
  vpc_uuid      = digitalocean_vpc.site[each.key].id
  version       = var.kubernetes_version
  ha            = true
  auto_upgrade  = false
  surge_upgrade = true
  control_plane_firewall {
    enabled           = true
    allowed_addresses = sort(tolist(var.operator_cidrs))
  }
  node_pool {
    name       = "application"
    size       = var.worker_size
    node_count = 3
  }
  lifecycle { prevent_destroy = true }
}
resource "digitalocean_database_cluster" "writer" {
  name                 = "${var.prefix}-postgres"
  engine               = "pg"
  version              = "16"
  size                 = var.database_size
  node_count           = 2
  region               = var.regions.primary
  private_network_uuid = digitalocean_vpc.site["primary"].id
  lifecycle { prevent_destroy = true }
}
resource "digitalocean_database_replica" "recovery" {
  cluster_id           = digitalocean_database_cluster.writer.id
  name                 = "${var.prefix}-recovery-db"
  region               = var.regions.recovery
  private_network_uuid = digitalocean_vpc.site["recovery"].id
  size                 = var.database_size
  lifecycle { prevent_destroy = true }
}
resource "digitalocean_database_firewall" "site" {
  for_each   = local.sites
  cluster_id = each.key == "primary" ? digitalocean_database_cluster.writer.id : digitalocean_database_replica.recovery.uuid
  rule {
    type  = "k8s"
    value = digitalocean_kubernetes_cluster.site[each.key].id
  }
}
output "cluster_ids" {
  value = { for k, c in digitalocean_kubernetes_cluster.site : k => c.id }
}
output "primary_database_id" {
  value = digitalocean_database_cluster.writer.id
}
output "replica_name" {
  value = digitalocean_database_replica.recovery.name
}
