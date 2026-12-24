"""A stand-in for Terraform. Starts a container the way terraform/runpod does, and deliberately leaves it running on destroy."""

import json
import os
import subprocess
import sys
from pathlib import Path

if sys.argv[1] == "version":
    print('{"terraform_version": "1.12.0"}')
    sys.exit()
folder, command, *options = sys.argv[1:]
option = dict(o.split("=", 1) for o in options if "=" in o)
if command == "apply":
    values = json.loads(Path(option["-var-file"]).read_text())
    start = (Path(folder.removeprefix("-chdir=")) / "start.sh").read_text()
    settings = {
        "SSH_PUBLIC_KEY": values["ssh_public_key"],
        "SSHD_CONFIG": values["sshd_config"],
        "FROM_THE_IMAGE": "yes",
        "TIME_LIMIT_S": values["time_limit_s"],
    }
    pod = "super-local-test-pod"
    run = ["docker", "run", "-d", "--name", pod, "--label", f"name={values['name']}"]
    run += [x for k, v in settings.items() for x in ("-e", f"{k}={v}")]
    subprocess.run([*run, pod, "bash", "-c", start], check=True)
    Path(option["-state"]).write_text("{}")
    print("key in use:", os.environ["RUNPOD_API_KEY"])  # must not reach the log
elif command == "output":
    print(json.dumps({"id": {"value": "p1"}}))
