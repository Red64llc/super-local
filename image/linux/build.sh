#!/bin/bash
# Builds the hardened Linux image in a virtual machine: build.sh FOLDER. Needs KVM, qemu, cloud-localds and uv.
# The result is FOLDER/super-local-linux.qcow2.
set -euo pipefail
base=https://cloud.debian.org/images/cloud/trixie/20261217-2695/debian-13-generic-amd64-20261217-2695.qcow2
sha512=9f1a8c1fbca490070086a4c815400a9e6da6815aabe14cc855f295177feb51b4d24eb88beeafcd8979231f7b0571b03cea264aa4a1c4eb8e18fcbcf8fb953c96
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1" && cd "$1"

curl -fsSLo base.img "$base"
echo "$sha512  base.img" | sha512sum --check
qemu-img convert -O qcow2 base.img disk.qcow2
qemu-img resize disk.qcow2 10G

ssh-keygen -qt ed25519 -N "" -f key
"$here/boot.sh" disk.qcow2 key.pub 22
address=(-i "127.0.0.1," -u root --private-key key -e ansible_port=2200)
# Ansible loads code for DSA, an old kind of SSH key, whether it is used or not. We use ed25519.
export PYTHONWARNINGS="ignore:DSA is deprecated"
export ANSIBLE_HOST_KEY_CHECKING=False ANSIBLE_COLLECTIONS_PATH=$PWD/collections
ansible-galaxy collection install --no-deps -r "$here/requirements.yml"
ansible-playbook "${address[@]}" "$here/hardened.yml"

pid=$(cat qemu.pid)
timeout 120 tail --pid="$pid" -f /dev/null # the machine switches itself off
# Scaleway cannot import zstd, so this uses the older compression.
qemu-img convert -O qcow2 -c -o compression_type=zlib disk.qcow2 super-local-linux.qcow2
rm -rf disk.qcow2 base.img key key.pub
ls -l super-local-linux.qcow2
