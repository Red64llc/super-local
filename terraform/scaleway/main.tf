terraform {
  required_version = ">= 1.12"
  required_providers {
    scaleway = {
      source  = "scaleway/scaleway"
      version = "~> 2.0"
    }
  }
}

variable "name" { type = string }
variable "machine_type" { type = string }
variable "location" { type = string }
variable "image" { type = string } # our own, see terraform/scaleway-image
variable "disk_gb" { type = number }
variable "ssh_public_key" { type = string }
variable "ssh_cidr" { type = string }

provider "scaleway" {
  zone = var.location
}

resource "scaleway_instance_ip" "bench" {
  tags = [var.name]
}

resource "scaleway_instance_security_group" "bench" {
  name                    = var.name
  inbound_default_policy  = "drop"
  outbound_default_policy = "accept"

  inbound_rule {
    action   = "accept"
    protocol = "TCP"
    port     = 2222
    ip_range = var.ssh_cidr
  }
}

resource "scaleway_instance_server" "bench" {
  name              = var.name
  type              = var.machine_type
  image             = var.image
  ip_id             = scaleway_instance_ip.bench.id
  security_group_id = scaleway_instance_security_group.bench.id
  tags              = [var.name]

  root_volume {
    name                  = var.name
    size_in_gb            = var.disk_gb
    volume_type           = "sbs_volume"
    delete_on_termination = true
  }

  user_data = {
    cloud-init = templatefile("${path.module}/cloud-init.yaml", { ssh_public_key = var.ssh_public_key })
  }
}

output "id" { value = scaleway_instance_server.bench.id }
output "host" { value = scaleway_instance_ip.bench.address }
output "port" { value = 2222 }
output "user" { value = "root" }
