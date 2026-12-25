"""`bench go` in a terminal of its own, with a run that would last forever. Only the renting is replaced."""

import fcntl
import os
import sys
import termios
import time
from pathlib import Path

from bench import __main__ as cli
from bench import guard, providers, report, stack, stock

fcntl.ioctl(
    0, termios.TIOCSCTTY, 0
)  # so that Ctrl+C and closing the window reach this process, as they would a real one
folder = Path(os.environ["TEST_FOLDER"])
stack.RUNS = folder / "runs"
for module in (guard, report, cli):
    module.RESULTS = folder / "results"
cli.load_dotenv = lambda path: None
providers.terraform_version = lambda: "1.12.0"
providers.shutil.which = lambda program: program
providers.find_image = lambda image: None
stock.ask_provider = lambda machine, cuda: (True, "US-TX-3 (high)")


def up(self):
    providers.call("POST", f"{providers.Runpod().base}/rent", {}, self.info["name"])
    self.show.layer("server")
    self.show.note("RENTED")
    while True:
        time.sleep(1)


stack.Stack.up = up
sys.exit(cli.main())
