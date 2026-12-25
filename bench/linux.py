"""Our hardened Linux image for virtual machines: stored on GitHub, copied once into the Scaleway account that uses it."""

import hashlib
import json
import os
import shutil
import subprocess
import urllib.request

from . import guard, providers
from .paths import ROOT, RUNS

MODULE = ROOT / "terraform/scaleway-image"


def terraform(*args):
    folder = RUNS / "linux"
    folder.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "TF_DATA_DIR": str(folder / ".terraform"), "TF_IN_AUTOMATION": "1"}
    return subprocess.run(
        ["terraform", f"-chdir={MODULE}", *args], env=env, check=True, stdout=subprocess.PIPE, text=True
    )


def arguments():
    wanted = guard.load("linux")
    variables = {"name": wanted["name"], "location": wanted["location"], "file": str(RUNS / "linux/image.qcow2")}
    return [
        "-auto-approve",
        "-input=false",
        "-no-color",
        f"-state={RUNS / 'linux/terraform.tfstate'}",
        *(f"-var={name}={value}" for name, value in variables.items()),
    ]


def download(url, sha256, path):
    """Download unless it is there already. Refuses a file that is not exactly the one this version of the code names."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        try:
            with urllib.request.urlopen(url, timeout=60, context=providers.TLS) as source, part.open("wb") as target:
                shutil.copyfileobj(source, target)
        except OSError as error:
            raise RuntimeError(f"Could not download the Linux image from {url}: {error}") from None
        part.rename(path)
    with path.open("rb") as file:
        found = hashlib.file_digest(file, "sha256").hexdigest()
    if found != sha256:
        path.unlink()
        raise guard.Refused(f"The downloaded Linux image is not the expected one ({found}). It was deleted.")


def copy():
    """Copy the image into the Scaleway account. Scaleway charges for storing it, see docs."""
    for variable in providers.Scaleway.needs:
        providers.env(variable)
    wanted = guard.load("linux")
    image = RUNS / "linux/image.qcow2"
    download(wanted["url"], wanted["sha256"], image)
    terraform("init", "-input=false", "-no-color", "-lockfile=readonly")
    terraform("apply", *arguments())
    (RUNS / "linux/copied").write_text(wanted["name"])


def delete():
    """Delete the copy in the Scaleway account."""
    terraform("init", "-input=false", "-no-color", "-lockfile=readonly")
    terraform("destroy", *arguments())
    (RUNS / "linux/copied").unlink(missing_ok=True)


def imported():
    """The Scaleway id of the copy. Refuses if this version of the image was not copied yet."""
    copied = RUNS / "linux/copied"
    if not copied.exists() or copied.read_text() != guard.load("linux")["name"]:
        raise guard.Refused("Scaleway does not have our hardened Linux image yet. Copy it with: uv run bench image")
    state = json.loads((RUNS / "linux/terraform.tfstate").read_text())
    return state["outputs"]["id"]["value"]
