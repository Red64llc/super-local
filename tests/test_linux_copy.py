"""Copying the Linux image into a Scaleway account, with a stand-in for Terraform."""

import hashlib
from http.server import BaseHTTPRequestHandler

import pytest

from bench import guard, linux, providers

FILE = b"a disk image"


class Release(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(FILE)


@pytest.fixture
def release(serve_http, monkeypatch, tmp_path):
    """A stored image, and a Terraform that writes the state a real one would."""
    wanted = {"name": "linux-1", "url": serve_http(Release), "location": "fr-par-2"}
    wanted["sha256"] = hashlib.sha256(FILE).hexdigest()
    real = guard.load
    monkeypatch.setattr(guard, "load", lambda name: wanted if name == "linux" else real(name))
    for variable in providers.Scaleway.needs:
        monkeypatch.setenv(variable, "k")
    program = tmp_path / "bin/terraform"
    program.parent.mkdir()
    program.write_text(
        "#!/bin/sh\nfor a; do case $a in -state=*) state=${a#-state=};; esac; done\n"
        'case "$*" in *" apply "*) echo \'{"outputs": {"id": {"value": "fr-par-2/abc"}}}\' > "$state";; esac\n'
    )
    program.chmod(0o755)
    monkeypatch.setenv("PATH", str(program.parent), prepend=":")
    return wanted


def test_copy_then_use_then_delete(release, bench):
    with pytest.raises(guard.Refused, match="uv run bench image"):
        linux.imported()
    assert bench("image") == 0
    assert linux.imported() == "fr-par-2/abc"
    release["name"] = "linux-2"  # a newer version of the code needs a newer image
    with pytest.raises(guard.Refused, match="uv run bench image"):
        linux.imported()
    release["name"] = "linux-1"
    assert bench("image", "--delete") == 0
    with pytest.raises(guard.Refused):
        linux.imported()


def test_a_changed_download_is_refused(release, bench, tmp_path, capsys):
    release["sha256"] = "0" * 64
    assert bench("image") == 2
    assert "not the expected one" in capsys.readouterr().err
    assert not (tmp_path / "runs/linux/image.qcow2").exists()
