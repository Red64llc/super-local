"""Direct calls to each provider, used to double-check that nothing is left running.

Terraform does the normal create and delete. This module does not trust it: it asks the provider
what exists, by name, and deletes leftovers. Every resource is named superlocal-<expiry>-<run>.
"""

import json
import os
import re
import time
import urllib.error
import urllib.request

from .guard import load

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
        with urllib.request.urlopen(request, timeout=60) as response:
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

    def catalog(self):
        for zone in self.zones:
            servers = call("GET", f"{self.base}/instance/v1/zones/{zone}/products/servers?per_page=100", self.headers)[
                "servers"
            ]
            for name, s in sorted(servers.items()):
                if s.get("gpu"):
                    yield f"{zone}  {name}  EUR {s.get('hourly_price')}/h"
        for image in call("GET", f"{self.base}/marketplace/v2/images?page_size=100", self.headers)["images"]:
            if "gpu" in json.dumps(image).lower():
                yield f"image  {image['label']}  {image['name']}"


ALL = {"runpod": Runpod, "scaleway": Scaleway}
