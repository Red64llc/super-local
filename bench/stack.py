"""Bring one machine up, reach its model server through SSH, and make sure it is gone afterwards."""

import contextlib
import http.client
import json
import os
import secrets
import shutil
import signal
import socket
import statistics
import subprocess
import time
import urllib.request

from . import engines, guard, linux, providers
from .paths import ROOT, RUNS
from .screen import Plain

GRACE_S = 600  # the machine deletes itself this long after the run should have deleted it
SSHD_CONFIG = ROOT / "terraform/runpod/sshd.conf"
HARDENING_CHECK = ROOT / "image/linux/check.sh"

# How to run {name}.sh on each kind of machine, where name is "model" or "router".
# A pod is itself the container. A virtual machine runs the container in Docker.
# Either way the server is a normal user, not the administrator: number 2000 in group 0, which vLLM's image is made for.
POD = {
    "start": ". /root/image.env; export HOME=/models HF_HOME=/models/huggingface; install -d -o 2000 -g 0 /models; "
    "install -o 2000 -m 400 {name}.sh /run/{name}.sh; cd /models; "
    "setsid setpriv --reuid=2000 --regid=0 --clear-groups --no-new-privs "
    "bash /run/{name}.sh > /root/{name}.log 2>&1 < /dev/null & echo $! > /root/{name}.pid",
    "alive": "kill -0 $(cat {name}.pid)",
    "stop": "p=$(cat {name}.pid); kill -- -$p; for i in $(seq 30); do kill -0 -- -$p || exit 0; sleep 1; done; "
    "kill -9 -- -$p; sleep 2",
    "log": "cat {name}.log",
}
DOCKER = {
    # The host network lets the server listen on the machine itself only. Docker's published ports would bypass the firewall.
    "start": "install -d -o 2000 -g 0 models; chown 2000 {name}.sh; "
    "docker run --detach --name={name} --gpus=all --ipc=host --network=host "
    "--user=2000:0 --cap-drop=ALL --security-opt=no-new-privileges --env=HOME=/models --env=HF_HOME=/models/huggingface "
    "--volume=$PWD/models:/models --workdir=/models --volume=$PWD/{name}.sh:/start.sh:ro --entrypoint=bash {image} /start.sh",
    "alive": "docker inspect --format={{.State.Running}} {name} | grep -q true",
    "stop": "docker rm --force {name}",
    "log": "docker logs {name} 2>&1",
}
FACTS = r"""
show() { printf '%s\t%s\n' "$1" "$(eval "$2" 2>/dev/null | head -n 1)"; }
show GPU 'nvidia-smi --query-gpu=name --format=csv,noheader'
show 'GPU driver' 'nvidia-smi --query-gpu=driver_version --format=csv,noheader'
show 'Linux kernel' 'uname -r'
show 'GPU memory' 'nvidia-smi --query-gpu=memory.total --format=csv,noheader'
show 'GPU power limit' 'nvidia-smi --query-gpu=power.limit --format=csv,noheader'
show CPU "sed -n 's/^model name.*: //p' /proc/cpuinfo"
show 'CPU threads on the host' 'grep -c ^processor /proc/cpuinfo'
show 'CPU limit of the container (microseconds, period)' 'cat /sys/fs/cgroup/cpu.max'
show 'Memory on the host' "awk '/MemTotal/ {printf \"%d GB\", \$2/1e6}' /proc/meminfo"
show 'Memory limit of the container (bytes)' 'cat /sys/fs/cgroup/memory.max'
show 'Disk' "df -h --output=size,fstype / | tail -n 1"
"""


class Leftover(Exception):
    pass


class NoneFree(RuntimeError):
    """The provider has no machine of this kind right now. Nothing was rented."""


class Stack:
    def __init__(self, run):
        self.dir = RUNS / run
        self.info = json.loads((self.dir / "run.json").read_text())
        self.key = self.dir / "ssh_key"
        self.tunnel = None
        self.show = Plain()

    # ---- create ----

    @classmethod
    def create(cls, names, hours, ssh_cidr):
        """Check limits, reserve the worst-case cost, and prepare the run. Creates nothing remote."""
        configs = [guard.configuration(name) for name in names]
        machine, engine = configs[0]["machine"], guard.pick("engines", configs[0]["engine"])
        limits = guard.load("limits")
        cost = guard.approve(guard.plan(configs, hours, limits), limits)
        for variable in providers.ALL[machine["provider"]].needs:
            if not os.environ.get(variable):
                raise guard.Refused(f"{variable} is not set. Put it in a file named .env, see .env.example.")
        if machine["provider"] != "runpod":
            ssh_cidr = ssh_cidr or own_address()
            if ssh_cidr.endswith("/0"):
                raise guard.Refused("--ssh-from must be your own address, for example 203.0.113.7/32.")
        run = secrets.token_hex(4)
        folder = RUNS / run
        folder.mkdir(parents=True)
        subprocess.run(
            ["ssh-keygen", "-qt", "ed25519", "-N", "", "-C", "super-local", "-f", folder / "ssh_key"], check=True
        )
        now = time.time()
        info = {
            "run": run,
            "configs": names,
            "provider": machine["provider"],
            "name": f"{providers.PREFIX}{int(now + hours * 3600)}-{run}",
            "started": now,
            "asked_at": None,  # when we first asked for a machine
            "deadline": now + hours * 3600,
            "usd_per_hour": guard.hourly_usd(machine, limits),
            "ssh_cidr": ssh_cidr,
            "key": secrets.token_hex(24),
            "image": engine["image"],
        }
        write_private(folder / "run.json", info)
        variables = {
            "name": info["name"],
            "machine_type": machine["type"],
            "disk_gb": guard.disk_gb(configs),
            "ssh_public_key": (folder / "ssh_key.pub").read_text().strip(),
            "location": machine["location"],
        }
        if machine["provider"] == "runpod":
            variables |= {
                "image": info["image"],
                "min_cuda": engine["min_cuda"],
                "sshd_config": SSHD_CONFIG.read_text(),
                "time_limit_s": round(hours * 3600 + GRACE_S),
            }
        else:
            variables |= {"image": linux.imported(), "ssh_cidr": ssh_cidr}
        write_private(folder / "vars.json", variables)
        guard.record(run, cost, f"{' '.join(names)}{guard.RESERVED}")
        return cls(run)

    def left(self):
        """Seconds until the run must stop. Raises once it is over."""
        seconds = self.info["deadline"] - time.time()
        if seconds <= 0:
            raise TimeoutError("The time limit for this run is over.")
        return seconds

    def save(self):
        write_private(self.dir / "run.json", self.info)

    def terraform(self, *args, timeout=None):
        module = ROOT / "terraform" / self.info["provider"]
        done = subprocess.run(
            ["terraform", f"-chdir={module}", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "TF_DATA_DIR": str(self.dir / ".terraform"), "TF_IN_AUTOMATION": "1"},
        )
        with (self.dir / "terraform.log").open("a") as log:
            log.write(self.without_secrets(done.stderr + (done.stdout if args[0] != "output" else "")))
        if done.returncode:
            shown = self.without_secrets(done.stderr)
            if "no longer any instances" in " ".join(shown.split()):  # Terraform breaks lines anywhere
                gpu = guard.configuration(self.info["configs"][0])["machine"]["gpu"]
                raise NoneFree(
                    f"Runpod has no free {gpu} that fits right now. Nothing was rented. "
                    "To see what can start now, for free: uv run bench stock"
                )
            reason = shown.partition("Error: ")[2][:1000] or shown[-1000:]
            raise RuntimeError(f"terraform {args[0]} failed: {reason.strip()}\nFull log: {self.dir / 'terraform.log'}")
        return done.stdout

    def without_secrets(self, text):
        """Logs are kept, and anyone can read them once the repository is public."""
        for variable in providers.ALL[self.info["provider"]].needs:
            text = text.replace(os.environ[variable], f"<{variable}>")
        return text

    def state_args(self):
        return [
            "-input=false",
            "-no-color",
            f"-state={self.dir / 'terraform.tfstate'}",
            f"-var-file={self.dir / 'vars.json'}",
        ]

    def up(self):
        if self.info["provider"] == "scaleway":
            machine = guard.configuration(self.info["configs"][0])["machine"]
            price = providers.Scaleway().price(machine["location"], machine["type"])
            if price > machine["price_per_hour"]:
                raise guard.Refused(f"Scaleway now charges EUR {price}/h. Update config/machines.json.")
            self.info["location"] = machine["location"]
        self.show.note("Preparing Terraform.")
        self.terraform("init", "-input=false", "-no-color", "-lockfile=readonly", timeout=self.left())
        self.show.note("Renting the machine.")
        self.apply()
        output = json.loads(self.terraform("output", "-json", f"-state={self.dir / 'terraform.tfstate'}"))
        address = {k: v["value"] for k, v in output.items()}
        if self.info["provider"] == "runpod":
            providers.Runpod().limit(address["id"], self.info["deadline"] + GRACE_S)
            self.show.note("Rented. Waiting for the machine to start, which includes downloading the engine.")
            address = self.wait_for_pod(address["id"])
        self.info["address"] = address
        self.show.note("Waiting for the machine to answer.")
        self.wait_for_ssh()
        self.show.layer("server")
        if self.info["provider"] == "scaleway":
            self.ssh("bash -s", providers.Scaleway().limit_script(address["id"], self.left() + GRACE_S))
            self.show.note("Locking the machine down and downloading the engine.")
            self.configure()
            self.show.layer("linux")
        self.info["machine_ready_s"] = round(time.time() - self.info["started"])
        self.info["facts"] = dict(line.split("\t", 1) for line in self.ssh(FACTS).splitlines())
        self.save()

    def apply(self):
        options = ["apply", "-auto-approve", *self.state_args()]
        self.info["asked_at"] = time.time()  # from here on, a machine may exist and cost money
        self.save()
        try:
            try:
                self.terraform(*options, timeout=self.left())
            except NoneFree:
                if self.info["provider"] != "runpod":
                    raise
                self.show.note("No such machine is free in the US. Trying Runpod's other locations.")
                self.terraform(*options, "-var=location=[]", timeout=self.left())
        except NoneFree:
            self.info["asked_at"] = None
            self.save()
            raise

    def wait_for_pod(self, id):
        api = providers.Runpod()
        while True:
            self.left()
            pod = api.pod(id)
            place = pod.get("dataCenterId")
            if pod.get("cost") and pod["cost"] > self.info["usd_per_hour"]:
                raise guard.Refused(
                    f"Runpod charges ${pod['cost']}/h, more than the ${self.info['usd_per_hour']:.2f}/h planned."
                )
            direct = (pod.get("ssh") or {}).get("direct")
            if direct and place:
                self.info["location"] = place
                return {"host": direct["host"], "port": direct["port"], "user": "root"}
            time.sleep(5)

    def ssh_options(self):
        a = self.info["address"]
        settings = {
            "IdentitiesOnly": "yes",
            "BatchMode": "yes",
            "UserKnownHostsFile": self.dir / "known_hosts",
            "StrictHostKeyChecking": "accept-new",
            "ConnectTimeout": 10,
            "ServerAliveInterval": 15,
        }
        options = [x for name, value in settings.items() for x in ("-o", f"{name}={value}")]
        return ["-i", str(self.key), "-p", str(a["port"]), *options], f"{a['user']}@{a['host']}"

    def wait_for_ssh(self):
        options, target = self.ssh_options()
        while subprocess.run(["ssh", *options, target, "true"], capture_output=True).returncode:
            self.left()
            time.sleep(5)

    def ssh(self, command, text=None, check=True, timeout=120):
        options, target = self.ssh_options()
        done = subprocess.run(
            ["ssh", *options, target, command], input=text or "", capture_output=True, text=True, timeout=timeout
        )
        if check and done.returncode:
            raise RuntimeError(f"A command on the machine failed: {done.stderr[-500:]}")
        return done.stdout if check else done.returncode == 0

    def configure(self):
        """Our Linux image comes hardened. What is left is to admit one address only, and to check that all of it holds."""
        port = self.info["address"]["port"]
        self.ssh("cloud-init status --wait > /dev/null || true", timeout=600)
        self.ssh(f"ufw allow proto tcp from {self.info['ssh_cidr']} to any port {port} && ufw delete allow {port}/tcp")
        self.ssh("bash -s", HARDENING_CHECK.read_text())
        self.ssh("nvidia-smi")
        self.ssh(f"docker pull --quiet {self.info['image']}", timeout=self.left())

    # ---- serve ----

    def server(self, action, name, then="", **options):
        commands = POD if self.info["provider"] == "runpod" else DOCKER
        command = commands[action] + then
        return self.ssh(command.replace("{image}", self.info["image"]).replace("{name}", name), **options)

    def start(self, name, script, port):
        """Start a server and wait until it answers. Returns the seconds that took, downloads included."""
        started = time.time()
        self.ssh(f"umask 077; cat > {name}.sh", script)
        self.server("start", name)
        self.open_tunnel(port)
        while not self.answers():
            self.left()
            if self.server("alive", name, check=False):
                if name == "model":
                    self.show.layer("engine")
                self.show.tail(self.last_words(name))
            elif self.ssh("true", check=False):
                raise RuntimeError(f"The {name} server stopped: {self.server('log', name)[-1500:]}")
            if self.tunnel.poll() is not None:
                self.open_tunnel(port)
            time.sleep(5)
        if name == "model":
            self.show.layer("engine")
        self.show.layer(name)
        return round(time.time() - started)

    def last_words(self, name):
        """The last line of a server's log, without our key. Empty if it cannot be read: it is only there to look at."""
        with contextlib.suppress(RuntimeError, subprocess.SubprocessError, UnicodeError):
            text = self.server("log", name, then=" | tail -c 400").replace(self.info["key"], "<key>")
            if len(text) >= 400:  # it may begin with the second half of our key
                text = text[len(self.info["key"]) :]
            return next((line.strip() for line in reversed(text.splitlines()) if line.strip()), "")
        return ""

    def serve(self, config):
        return self.start("model", engines.script(config, self.info["key"]), engines.PORT)

    def start_router(self):
        """Put the router in front of the running engine. From here on, requests go through it."""
        return self.start("router", engines.router_script(self.info["key"]), engines.ROUTER_PORT)

    def stop(self, name, log):
        self.close_tunnel()
        self.show.layer(name, up=False)
        log.parent.mkdir(exist_ok=True)
        with contextlib.suppress(RuntimeError, subprocess.SubprocessError):  # the machine is deleted anyway
            log.write_text(self.server("log", name))
            self.server("stop", name, check=False)

    # ---- use ----

    def open_tunnel(self, port):
        self.close_tunnel()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        options, target = self.ssh_options()
        forward = ["-N", "-o", "ExitOnForwardFailure=yes", "-L", f"127.0.0.1:{self.port}:127.0.0.1:{port}"]
        quiet = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        self.tunnel = subprocess.Popen(["ssh", *options, *forward, target], **quiet)

    def close_tunnel(self):
        if self.tunnel:
            self.tunnel.terminate()
            self.tunnel.wait()
            self.tunnel = None

    def request(self, path, body=None):
        """Seconds the server took to answer, or None if it did not."""
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            json.dumps(body).encode() if body else None,
            {"Authorization": f"Bearer {self.info['key']}", "Content-Type": "application/json"},
        )
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                response.read()
                return time.perf_counter() - start
        except (OSError, http.client.HTTPException):
            return None

    def answers(self):
        """Ready means a real reply: some engines open their port long before the model is loaded."""
        return (
            self.request(
                "/v1/chat/completions",
                {"model": engines.SERVED_NAME, "max_tokens": 1, "messages": [{"role": "user", "content": "Hello"}]},
            )
            is not None
        )

    def round_trip_ms(self):
        times = [t * 1000 for t in (self.request("/v1/models") for _ in range(10)) if t is not None]
        return statistics.median(times) if times else None

    def url(self):
        return f"http://127.0.0.1:{self.port}/v1/chat/completions"

    # ---- delete ----

    def still_listed(self):
        """Whether the provider still has something of this run. If it cannot be asked, assume so: that never hides a cost."""
        try:
            return any(
                name.startswith(self.info["name"]) for _, _, name in providers.ALL[self.info["provider"]]().list()
            )
        except (RuntimeError, OSError):
            return True

    def down(self):
        """Delete with Terraform, then ask the provider. Raises Leftover unless the provider lists nothing."""
        self.close_tunnel()
        listed = self.still_listed()
        if (self.dir / "terraform.tfstate").exists():
            for attempt in range(3):
                try:
                    self.terraform("destroy", "-auto-approve", *self.state_args(), timeout=900)
                    break
                except (RuntimeError, subprocess.TimeoutExpired) as error:
                    print(f"Delete attempt {attempt + 1} failed: {error}", flush=True)
                    time.sleep(5)
        sweep(self.info["provider"], lambda name: name.startswith(self.info["name"]))
        # A machine that was gone already had deleted itself by then at the latest.
        end = time.time() if listed else min(time.time(), self.info["deadline"] + GRACE_S)
        since = self.info.get("asked_at", self.info["started"])  # older runs did not save asked_at
        cost = self.info["usd_per_hour"] * max(0, end - since) / 3600 if since else 0
        guard.record(self.info["run"], cost, f"{' '.join(self.info['configs'])}, deleted, estimate")
        self.info["cost_usd"] = cost
        self.save()
        shutil.rmtree(self.dir / ".terraform", ignore_errors=True)
        for secret in ("vars.json", "ssh_key", "terraform.tfstate", "terraform.tfstate.backup"):
            (self.dir / secret).unlink(missing_ok=True)
        return cost


def unfinished():
    """Runs started from here that are not confirmed deleted. One may still be going in another window."""
    stacks = [Stack(path.parent.name) for path in sorted(RUNS.glob("*/run.json"))]
    return [stack for stack in stacks if "cost_usd" not in stack.info]


def sweep(provider, match, tries=20, wait=15):
    """Delete every matching resource and wait until the provider lists none."""
    problem = shown = "still listed"
    for _ in range(tries):
        try:
            api = providers.ALL[provider]()
            left = [x for x in api.list() if match(x[2])]
            if not left:
                return
            problem = ", ".join(f"{kind} {name}" for kind, _, name in left)
            for kind, id, name in left:
                print(f"Deleting leftover {kind} {name}", flush=True)
                try:
                    api.delete(kind, id)
                except RuntimeError as error:  # for example a disk still attached to a machine being deleted
                    print(f"  not yet: {error}", flush=True)
        except (RuntimeError, OSError) as error:
            problem = f"could not check: {error}"
            if problem != shown:
                print(f"{provider}: {problem}\nTrying again for up to {tries * wait // 60} minutes.", flush=True)
                shown = problem
        time.sleep(wait)
    raise Leftover(f"{provider}: {problem}")


def own_address():
    with urllib.request.urlopen("https://checkip.amazonaws.com", timeout=30, context=providers.TLS) as response:
        return response.read().decode().strip() + "/32"


def write_private(path, data):
    path.touch(mode=0o600)
    path.write_text(json.dumps(data, indent=1))


@contextlib.contextmanager
def no_interrupts():
    """Ctrl-C must not cut a delete short."""
    old = {s: signal.signal(s, signal.SIG_IGN) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        yield
    finally:
        for s, handler in old.items():
            signal.signal(s, handler)
