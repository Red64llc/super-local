"""Starts the finished Linux image in a virtual machine and uses it the way a run on Scaleway does. GitHub runs this.

LINUX_IMAGE names the image file. There is no GPU here, so the driver itself and vLLM are not tested.
"""

import json
import os
import socket
import subprocess
import time
from pathlib import Path

import pytest

from bench import engines, stack
from bench.paths import ROOT

IMAGE = os.environ.get("LINUX_IMAGE")
pytestmark = pytest.mark.skipif(not IMAGE, reason="needs LINUX_IMAGE")
SSH, OLD_SSH, OTHER = 2200, 2201, 2202  # where image/linux/boot.sh puts the machine's ports 2222, 22 and 9000


@pytest.fixture(scope="module")
def machine(tmp_path_factory):
    """The real Stack, pointed at a virtual machine on this computer."""
    folder = tmp_path_factory.mktemp("machine")
    disk = ["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2", "-b", str(Path(IMAGE).resolve())]
    subprocess.run([*disk, "disk.qcow2", "24G"], cwd=folder, check=True)
    (folder / "run.json").write_text(
        json.dumps({
            "provider": "scaleway",
            "deadline": time.time() + 800,
            "key": "secret",
            "ssh_cidr": "10.0.2.2/32",  # what this computer looks like from inside
            "address": {"host": "127.0.0.1", "port": SSH, "user": "root"},
        })
    )  # fmt: skip
    subprocess.run(["ssh-keygen", "-qt", "ed25519", "-N", "", "-f", folder / "ssh_key"], check=True)
    subprocess.run([ROOT / "image/linux/boot.sh", "disk.qcow2", "ssh_key.pub", "2222"], cwd=folder, check=True)
    machine = object.__new__(stack.Stack)
    machine.dir, machine.key, machine.tunnel = folder, folder / "ssh_key", None
    machine.info = json.loads((folder / "run.json").read_text())
    try:
        started = time.time()
        while time.time() < started + 180:
            options, target = machine.ssh_options()
            if subprocess.run(["ssh", *options, target, "true"], capture_output=True).returncode == 0:
                break
            time.sleep(2)
        else:
            pytest.fail("No SSH. The machine said:\n" + (folder / "console.log").read_text(errors="replace")[-6000:])
        print(f"SSH answered after {time.time() - started:.0f} s")
        yield machine
    finally:
        machine.close_tunnel()
        subprocess.run(["pkill", "-F", folder / "qemu.pid"], check=False)


def answers(port):
    """Whether the machine sends anything back. The virtual network accepts every connection itself."""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
        connection.settimeout(5)
        try:
            return bool(connection.recv(10))
        except OSError:
            return False


def test_hardened_before_we_touch_it(machine):
    machine.ssh("bash -s", stack.HARDENING_CHECK.read_text())


def test_no_password_and_no_other_port(machine):
    options, target = machine.ssh_options()
    password = ["-o", "PubkeyAuthentication=no", "-o", "PreferredAuthentications=password,keyboard-interactive"]
    refused = subprocess.run(["ssh", *password, *options, target, "true"], capture_output=True, text=True)
    assert "Permission denied (publickey)" in refused.stderr
    assert answers(SSH)
    assert not answers(OLD_SSH)


def test_the_firewall_blocks_a_program_that_listens(machine):
    machine.ssh("systemd-run --unit=talk python3 -c \"import socket as s; c=s.create_server(('', 9000)); "
                "exec('while True: c.accept()[0].send(b\\'hello\\')')\"")  # fmt: skip
    time.sleep(1)
    machine.ssh(
        "python3 -c \"import socket as s; assert s.create_connection(('127.0.0.1', 9000)).recv(5) == b'hello'\""
    )
    assert not answers(OTHER)
    machine.ssh("systemctl stop talk")


def test_what_built_the_image_is_gone(machine):
    tools = "/usr/bin/*gcc* /usr/bin/*cpp* /usr/bin/ld /usr/bin/make /usr/sbin/dkms /usr/src/linux* /var/lib/dkms"
    assert machine.ssh(f"ls -d {tools} 2>/dev/null || true") == ""


def test_only_what_it_needs_is_installed(machine):
    listed = machine.ssh("dpkg-query --show --showformat '${db:Status-Status} ${Package} ${Version}\\n'")
    packages = [line.split(maxsplit=1)[1] for line in listed.splitlines() if line.startswith("installed ")]
    Path(IMAGE).with_name("packages.txt").write_text("\n".join(packages) + "\n")  # stored next to the image
    print(f"{len(packages)} packages")
    names = {package.split()[0] for package in packages}
    unwanted = ("mysql", "mariadb", "postgresql", "apache2", "nginx", "avahi", "telnet", "tcpdump", "socat", "screen",
                "vim", "wget", "reportbug", "qemu", "xserver", "gcc", "g++", "cpp", "make", "dkms", "binutils",
                "linux-headers", "libc6-dev")  # fmt: skip
    found = {name for name in names if name.startswith(unwanted)} - {"gcc-14-base"}  # which holds no compiler
    assert not found


def test_the_disk_grows_to_fill_the_machine(machine):
    assert int(machine.ssh("df --output=size --block-size=1G / | tail -1")) > 20


def test_the_gpu_software_fits_together(machine):
    driver = machine.ssh("modinfo --field version nvidia nvidia-uvm").split()
    tools = machine.ssh("dpkg-query --show --showformat '${Version}' nvidia-driver-cuda")
    assert len(set(driver)) == 1
    machine.ssh(
        "grep -q 'NVIDIA Driver License Agreement' /usr/share/doc/nvidia-driver-cuda/copyright"
    )  # it must come along
    assert tools.startswith(driver[0])
    assert "pci=realloc" in machine.ssh("cat /proc/cmdline")
    assert "nvidia" in machine.ssh("docker info --format '{{json .Runtimes}}'")


def test_the_last_steps_of_a_run(machine, monkeypatch):
    known = machine.ssh
    skip = ("nvidia-smi", "docker pull")
    monkeypatch.setattr(machine, "ssh", lambda c, *a, **k: "" if c.startswith(skip) else known(c, *a, **k))
    machine.info["address"]["port"], outside = 2222, SSH
    monkeypatch.setattr(machine, "ssh_options", lambda real=machine.ssh_options: with_port(real(), outside))
    machine.info["image"] = "none"
    machine.configure()
    rules = known("ufw status")
    assert "2222/tcp" in rules
    assert "10.0.2.2" in rules
    assert "Anywhere  " not in rules.replace("ALLOW       Anywhere", "Anywhere  ")
    machine.info["address"]["port"] = SSH


def with_port(found, port):
    options, target = found
    return [str(port) if before == "-p" else x for before, x in zip(["", *options], options, strict=False)], target


@pytest.mark.parametrize(
    ("engine", "source"),
    [("ollama", "qwen2.5:0.5b"), ("llama.cpp", "Qwen/Qwen2.5-0.5B-Instruct-GGUF:Q4_K_M")],
)
def test_real_engine_and_small_model_as_a_normal_user(machine, monkeypatch, engine, source):
    base = json.loads((ROOT / "config/engines.json").read_text())[engine]["base"]
    machine.info["image"] = base
    machine.ssh(f"docker pull --quiet {base}", timeout=900)
    without_gpu = stack.DOCKER | {"start": stack.DOCKER["start"].replace("--gpus=all ", "")}
    monkeypatch.setattr(stack, "DOCKER", without_gpu)
    script = engines.script({"engine": engine, "model": {"source": source, "args": []}, "args": []}, "secret")
    try:
        print(engine, "answered after", machine.start("model", script, engines.PORT), "s")
    except (RuntimeError, TimeoutError):
        print(machine.ssh("docker logs --tail 40 model 2>&1; df -h /; free -m; uptime", check=False))
        raise
    users = {line.split()[0] for line in machine.ssh("docker top model -eo uid,pid").splitlines()[1:]}
    machine.stop("model", machine.dir / "model.log")
    assert users == {"2000"}
    machine.ssh(f"docker image rm --force {base} && fstrim /", timeout=300)  # gives the space back
