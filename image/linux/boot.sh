#!/bin/bash
# Starts a disk image in the background, the way Scaleway would: boot.sh DISK PUBLIC_KEY SSH_PORT.
# SSH answers on port 2200 of this computer. Ports 2201 and 2202 lead to ports 22 and 9000, to test that they are closed.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
sed "s|\${ssh_public_key}|$(cat "$2")|" "$here/../../terraform/scaleway/cloud-init.yaml" > user-data
cloud-localds seed.img user-data
cp /usr/share/OVMF/OVMF_VARS_4M.fd uefi.fd
qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp "$(($(nproc) > 1 ? $(nproc) - 1 : 1))" -m 8G -display none -daemonize -pidfile qemu.pid \
  -serial file:console.log \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd -drive if=pflash,format=raw,file=uefi.fd \
  -device virtio-scsi-pci -drive "file=$1,if=none,id=disk,discard=unmap" -device scsi-hd,drive=disk \
  -drive file=seed.img,if=virtio,format=raw,readonly=on \
  -nic "user,model=virtio-net-pci,hostfwd=tcp:127.0.0.1:2200-:$3,hostfwd=tcp:127.0.0.1:2201-:22,hostfwd=tcp:127.0.0.1:2202-:9000"
