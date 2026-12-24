#!/bin/bash
# Builds the hardened Linux image in a virtual machine: build.sh FOLDER. Needs KVM, qemu, cloud-localds and uv.
# The result is FOLDER/super-local-linux.qcow2.
set -euo pipefail
base=https://cloud-images.ubuntu.com/minimal/releases/noble/release-20261211/ubuntu-24.04-minimal-cloudimg-amd64.img
sha256=998917f30f02a11770923b651ee0b8526b54096b375981b4b3d1fbf232e59b60
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1" && cd "$1"

curl -fsSLo base.img "$base"
echo "$sha256  base.img" | sha256sum --check
qemu-img convert -O qcow2 base.img disk.qcow2
qemu-img resize disk.qcow2 10G

ssh-keygen -qt ed25519 -N "" -f key
"$here/boot.sh" disk.qcow2 key.pub 22
address=(-i "127.0.0.1," -u root --private-key key -e ansible_port=2200)
export ANSIBLE_HOST_KEY_CHECKING=False ANSIBLE_COLLECTIONS_PATH=$PWD/collections
ansible-galaxy collection install -r "$here/requirements.yml"
ansible-playbook "${address[@]}" "$here/hardened.yml"

pid=$(cat qemu.pid)
timeout 120 tail --pid="$pid" -f /dev/null # the machine switches itself off
# Scaleway cannot import zstd, so this uses the older compression.
qemu-img convert -O qcow2 -c -o compression_type=zlib disk.qcow2 super-local-linux.qcow2
rm -rf disk.qcow2 base.img key key.pub
ls -l super-local-linux.qcow2
