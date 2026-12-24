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
variable "image" { type = string }
variable "disk_gb" { type = number }
variable "ssh_public_key" { type = string }
variable "ssh_cidr" { type = string }

provider "scaleway" {
  zone = var.location
}

data "scaleway_marketplace_image" "gpu" {
  label         = var.image
  instance_type = var.machine_type
  image_type    = "instance_sbs"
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
    port     = 22
    ip_range = var.ssh_cidr
  }
}

resource "scaleway_instance_server" "bench" {
  name              = var.name
  type              = var.machine_type
  image             = data.scaleway_marketplace_image.gpu.id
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
    cloud-init = "#cloud-config\nusers:\n  - name: root\n    ssh_authorized_keys:\n      - ${var.ssh_public_key}\n"
  }
}

output "id" { value = scaleway_instance_server.bench.id }
output "host" { value = scaleway_instance_ip.bench.address }
output "port" { value = 22 }
output "user" { value = "root" }
