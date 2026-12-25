# A Runpod pod is a container, not a machine: only SSH and the model server can be locked down here.
terraform {
  required_version = ">= 1.12"
  required_providers {
    runpod = {
      source  = "runpod/runpod"
      version = "~> 2.0"
    }
  }
}

provider "runpod" {}

variable "name" { type = string }
variable "machine_type" { type = string }
variable "location" { type = list(string) }
variable "disk_gb" { type = number }
variable "ssh_public_key" { type = string }
variable "sshd_config" { type = string }
variable "image" { type = string }
variable "min_cuda" { type = string }
variable "time_limit_s" { type = number }

resource "runpod_pod" "bench" {
  name             = var.name
  image            = var.image
  gpu_type_id      = var.machine_type
  gpu_count        = 1
  cloud            = "SECURE"
  data_center_ids  = length(var.location) > 0 ? var.location : null # empty: anywhere at Runpod
  disk             = var.disk_gb
  ports            = ["22/tcp"]   # the model server is reached through SSH only
  min_cuda_version = var.min_cuda # what the image needs
  args = jsonencode({
    entrypoint = ["bash", "-c"]
    cmd        = [file("${path.module}/start.sh")]
  })
  env = {
    SSH_PUBLIC_KEY = var.ssh_public_key
    SSHD_CONFIG    = var.sshd_config
    TIME_LIMIT_S   = var.time_limit_s
  }
}

output "id" { value = runpod_pod.bench.id }
