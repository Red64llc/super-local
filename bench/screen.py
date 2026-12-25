"""What a run tells the person watching. `Plain` prints lines. `bench go` draws the same events, see game.py."""

import contextlib
import sys


class Plain:
    def running(self, stack, configs, workloads):
        """Around the whole run, the delete included."""
        return contextlib.nullcontext()

    def note(self, text):
        """What is happening now."""
        print(text, flush=True)

    def problem(self, text):
        print(text, flush=True)

    def layer(self, name, up=True):
        """A part of the stack really started (or stopped): server, linux, engine, model or router."""

    def tail(self, text):
        """The last thing a server wrote to its log while we wait for it."""

    def serving(self, config):
        """This configuration comes next."""

    def testing(self, label, workload, folder):
        steps = ", ".join(map(str, workload["users"]))
        self.note(f"Testing {label}, with {steps} user{'s' if len(workload['users']) > 1 else ''} at once")

    def measured(self, level):
        """One step of a test finished: a number of users at once."""
        users = f"{level['users']} user{'s' if level['users'] > 1 else ''} at once"
        first = level["first_token_s_p50"]
        first = "no reply" if first is None else f"first word after {first:.2f} s"
        self.note(f"  {users}: {first}, {level['total_tokens_per_s']:.0f} tokens per second in all")

    def deleting(self, text):
        self.note(text)

    def summary(self):
        """After the run, once everything is deleted."""

    def deleted(self, cost):
        self.note(f"Deleted, and the provider lists nothing left. Estimated cost ${cost:.2f}.")


class Unbreakable:
    """Output that never raises. If the window is closed, a failing print must not keep us from deleting the machine."""

    def __init__(self, stream):
        self.stream = stream

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def write(self, text):
        with contextlib.suppress(OSError, ValueError):
            return self.stream.write(text)
        return len(text)

    def flush(self):
        with contextlib.suppress(OSError, ValueError):
            self.stream.flush()


def unbreakable_output():
    return contextlib.redirect_stdout(Unbreakable(sys.stdout))
