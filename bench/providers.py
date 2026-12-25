"""Direct calls to each provider, used to double-check that nothing is left running.

Terraform does the normal create and delete. This module does not trust it: it asks the provider
what exists, by name, and deletes leftovers. Every resource is named superlocal-<expiry>-<run>.
"""

import json
import os
import re
import shutil
import ssl
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

import certifi

from .guard import Refused, load

# Some Pythons on a Mac come without any certificates, so bring a list. The system's own still count too.
TLS = ssl.create_default_context()
TLS.load_verify_locations(certifi.where())
TERRAFORM = (1, 12)  # also in terraform/*/main.tf. 1.11.2 cannot read the signing key of Runpod's provider.
PREFIX = "superlocal-"
NAME = re.compile(r"^superlocal-(\d{10})-([a-z0-9]+)")


def expiry(name):
    match = NAME.match(name or "")
    return int(match.group(1)) if match else None


def call(method, url, headers, body=None):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url, data, {"Content-Type": "application/json", "User-Agent": "super-local", **headers}, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=60, context=TLS) as response:
            text = response.read()
            return json.loads(text) if text else None
    except urllib.error.HTTPError as error:
        if error.code == 404 and method == "DELETE":
            return None  # already gone
        raise RuntimeError(f"{method} {url} answered {error.code}: {error.read()[:300]!r}") from None


def env(name):
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is not set")
    return value


class Runpod:
    needs = ("RUNPOD_API_KEY",)

    def __init__(self):
        self.base = os.environ.get("RUNPOD_API_BASE_URL", "https://api.runpod.io") + "/v2"
        self.headers = {"Authorization": f"Bearer {env('RUNPOD_API_KEY')}"}

    def list(self):
        found, cursor = [], None
        while True:
            page = call("GET", f"{self.base}/pods" + (f"?cursor={cursor}" if cursor else ""), self.headers)
            found += [("pod", p["id"], p["name"]) for p in page["pods"] if (p["name"] or "").startswith(PREFIX)]
            if not page["pagination"]["hasNextPage"]:
                return found
            cursor = page["pagination"]["nextCursor"]

    def delete(self, kind, id):
        call("DELETE", f"{self.base}/pods/{id}", self.headers)

    def stock(self, gpu, min_cuda, cloud="SECURE"):
        """Where a GPU is free now, and whether few or many are: LOW, MEDIUM or HIGH. Empty if nowhere.

        Partner-hosted machines (COMMUNITY) belong to no data center, so for them the place is "partners".
        """
        query = {"include": "AVAILABILITY", "product": "POD", "cloud": cloud}
        if min_cuda:
            query["minCudaVersion"] = min_cuda
        gpus = call("GET", f"{self.base}/catalog/gpus?{urllib.parse.urlencode(query)}", self.headers)["gpus"]
        found = next((g for g in gpus if g["id"] == gpu), {})
        places = {d["id"]: d["availability"] for d in found.get("dataCenters") or []}
        if cloud == "COMMUNITY":
            places = {"partners": found.get("availability", "NONE")}
        return {place: level for place, level in places.items() if level != "NONE"}

    def pod(self, id):
        return call("GET", f"{self.base}/pods/{id}", self.headers)

    def limit(self, id, deadline):
        """Have Runpod delete the pod when its container ends, and stop it at the deadline whatever happens.

        The container ends itself at the deadline, see terraform/runpod/start.sh. Terraform cannot set these two fields yet.
        """
        stop_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(deadline))
        restarts = {"policy": "NEVER", "terminateOnExit": True}
        call("PATCH", f"{self.base}/pods/{id}", self.headers, {"restarts": restarts, "stopAt": stop_at})
        pod = self.pod(id)
        if not pod.get("stopAt") or not (pod.get("restarts") or {}).get("terminateOnExit"):
            raise RuntimeError("Runpod did not accept the time limit, so the run is not safe to continue.")


class Scaleway:
    needs = ("SCW_ACCESS_KEY", "SCW_SECRET_KEY", "SCW_DEFAULT_PROJECT_ID")

    def __init__(self):
        self.base = os.environ.get("SCW_API_URL", "https://api.scaleway.com")
        self.zones = sorted({m["location"] for m in load("machines").values() if m["provider"] == "scaleway"})
        self.headers = {"X-Auth-Token": env("SCW_SECRET_KEY")}

    def pages(self, path, field):
        page = 1
        while True:
            items = call("GET", f"{self.base}{path}?per_page=100&page_size=100&page={page}", self.headers)[field]
            yield from items
            if len(items) < 100:
                return
            page += 1

    def list(self):
        found = []
        for zone in self.zones:
            for s in self.pages(f"/instance/v1/zones/{zone}/servers", "servers"):
                if s["name"].startswith(PREFIX):
                    found.append((f"server/{zone}", s["id"], s["name"]))
            for v in self.pages(f"/instance/v1/zones/{zone}/volumes", "volumes"):
                if v["name"].startswith(PREFIX):
                    found.append((f"volume/{zone}", v["id"], v["name"]))
            for v in self.pages(f"/block/v1/zones/{zone}/volumes", "volumes"):
                if v["name"].startswith(PREFIX):
                    found.append((f"block/{zone}", v["id"], v["name"]))
            for ip in self.pages(f"/instance/v1/zones/{zone}/ips", "ips"):
                tag = next((t for t in ip.get("tags", []) if t.startswith(PREFIX)), None)
                if tag:
                    found.append((f"ip/{zone}", ip["id"], tag))
        return found

    def delete(self, kind, id):
        kind, zone = kind.split("/")
        if kind == "server":
            server = call("GET", f"{self.base}/instance/v1/zones/{zone}/servers/{id}", self.headers)["server"]
            if server["state"] == "running":  # terminate also deletes the attached local disks
                call(
                    "POST",
                    f"{self.base}/instance/v1/zones/{zone}/servers/{id}/action",
                    self.headers,
                    {"action": "terminate"},
                )
            else:
                call("DELETE", f"{self.base}/instance/v1/zones/{zone}/servers/{id}", self.headers)
        elif kind == "block":
            call("DELETE", f"{self.base}/block/v1/zones/{zone}/volumes/{id}", self.headers)
        else:
            call("DELETE", f"{self.base}/instance/v1/zones/{zone}/{kind}s/{id}", self.headers)

    def limit_script(self, id, seconds):
        """Commands for the machine to delete itself. Shutting down is not enough, because Scaleway keeps charging for that."""
        zone, server = id.split("/")
        url = f"{self.base}/instance/v1/zones/{zone}/servers/{server}/action"
        return f"""set -eu
umask 077
cat > /root/time-limit <<'END'
header = "X-Auth-Token: {env("SCW_SECRET_KEY")}"
header = "Content-Type: application/json"
data = "{{\\"action\\": \\"terminate\\"}}"
url = "{url}"
fail
silent
show-error
END
systemd-run --unit=time-limit --on-active={seconds:.0f} --timer-property=AccuracySec=10s \\
  --property=Restart=on-failure --property=RestartSec=60 curl --config /root/time-limit
"""

    def price(self, zone, type):
        servers = call("GET", f"{self.base}/instance/v1/zones/{zone}/products/servers?per_page=100", self.headers)[
            "servers"
        ]
        return servers[type]["hourly_price"]

    def stock(self, zone, type):
        """How many of a machine type are free: available, scarce or shortage."""
        url = f"{self.base}/instance/v1/zones/{zone}/products/servers/availability?per_page=100"
        return call("GET", url, self.headers)["servers"][type]["availability"]

    def catalog(self):
        for zone in self.zones:
            servers = call("GET", f"{self.base}/instance/v1/zones/{zone}/products/servers?per_page=100", self.headers)[
                "servers"
            ]
            for name, s in sorted(servers.items()):
                if s.get("gpu"):
                    yield f"{zone}  {name}  EUR {s.get('hourly_price')}/h"


ALL = {"runpod": Runpod, "scaleway": Scaleway}


def checks(provider, image):
    """What would stop a run, as (name, function) pairs. A function returns what it found, or raises Refused."""

    def programs():
        for program in ("ssh", "ssh-keygen"):
            if not shutil.which(program):
                raise Refused(f"{program} is not installed, or not on your PATH. See docs/setup.md.")
        return "installed"

    def terraform():
        if not shutil.which("terraform"):
            raise Refused("terraform is not installed, or not on your PATH. See docs/setup.md.")
        version, oldest = terraform_version(), ".".join(map(str, TERRAFORM))
        if tuple(int(n) for n in version.split(".")[:2]) < TERRAFORM:
            raise Refused(
                f"Your Terraform is {version}, but {oldest} or newer is needed. On a Mac with "
                "Homebrew: brew uninstall terraform; brew install hashicorp/tap/terraform. "
                "Homebrew's own package is no longer updated."
            )
        return f"{version} ({oldest} or newer is needed)"

    def key():
        for variable in ALL[provider].needs:
            if not os.environ.get(variable):
                raise Refused(f"{variable} is not set. Put it in a file named .env, see .env.example.")
        try:
            ALL[provider]().list()
        except (RuntimeError, OSError) as error:
            raise Refused(f"{provider} cannot be reached with your key: {error}") from None
        return "accepted for reading. Only renting shows whether it may also rent"

    def engine():
        try:
            find_image(image)
        except (RuntimeError, OSError) as error:
            raise Refused(f"The machine could not download {image}. Is the package public? {error}") from None
        return image.rpartition("/")[2]

    return [
        (f"{provider.capitalize()} key", key),
        ("Terraform", terraform),
        ("SSH", programs),
        ("Engine image", engine),
    ]


def preflight(provider, image):
    """Find what would stop a run while that is still free: before anything is rented."""
    for _, check in checks(provider, image):
        check()


def terraform_version():
    done = subprocess.run(["terraform", "version", "-json"], capture_output=True, text=True, timeout=60)
    if done.returncode:
        raise Refused(f"terraform version failed: {done.stderr.strip()[-1000:]}")
    return json.loads(done.stdout)["terraform_version"]


def find_image(image):
    """Ask the registry for an image the way a rented machine does: without an account. Raises if it is refused."""
    registry, _, rest = image.partition("/")
    path, _, version = rest.partition("@") if "@" in rest else rest.rpartition(":")
    name = path.partition(":")[0]
    token = call("GET", f"https://{registry}/token?scope=repository:{name}:pull", {})["token"]
    kinds = "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.v2+json"
    accept = f"{kinds}, application/vnd.oci.image.manifest.v1+json"
    url = f"https://{registry}/v2/{name}/manifests/{version}"
    call("GET", url, {"Authorization": f"Bearer {token}", "Accept": accept})
