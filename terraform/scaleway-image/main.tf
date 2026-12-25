# Copies our hardened Linux image into a Scaleway account. Scaleway can only import it from its own Object Storage.
terraform {
  required_version = ">= 1.12"
  required_providers {
    scaleway = {
      source  = "scaleway/scaleway"
      version = "~> 2.0"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.0"
    }
  }
}

variable "name" { type = string }
variable "file" { type = string }
variable "location" { type = string }

provider "scaleway" {
  zone   = var.location
  region = regex("^[a-z]+-[a-z]+", var.location)
}

resource "random_id" "bucket" {
  byte_length = 4
}

resource "scaleway_object_bucket" "image" {
  name = "super-local-${random_id.bucket.hex}" # must differ from every other bucket at Scaleway
}

resource "scaleway_object" "image" {
  bucket = scaleway_object_bucket.image.id
  key    = "${var.name}.qcow2"
  file   = var.file
}

resource "scaleway_block_snapshot" "image" {
  name = var.name
  import {
    bucket = scaleway_object_bucket.image.name
    key    = scaleway_object.image.key
  }
}

resource "scaleway_instance_image" "image" {
  name           = var.name
  root_volume_id = scaleway_block_snapshot.image.id
}

output "id" { value = scaleway_instance_image.image.id }
