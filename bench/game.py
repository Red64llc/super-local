"""The picture `bench go` shows during a run: the stack from the README, built layer by layer.

A layer lands when that part has really started, and the counts, speeds, time and cost are measured or calculated, never
invented. The crowd is as large as the number of simulated users. Stars and speech bubbles are decoration.
"""

import contextlib
import json
import math
import sqlite3
import time
from collections import namedtuple
from functools import cache, lru_cache

from rich import box
from rich.console import Group
from rich.live import Live
from rich.measure import Measurement
from rich.panel import Panel
from rich.segment import Segment
from rich.style import Style
from rich.table import Table
from rich.text import Text

from . import guard, report
from .engines import context_tokens
from .load import goes_on, good, steps_done
from .screen import Plain

BACK, INK, DIM = "#0B2027", "#F6F1E7", "#8FA6A9"
# From the bottom up, in the colors of docs/images/layers.svg.
COLORS = {"server": "#E9814A", "linux": "#F0B443", "engine": "#A9C85A", "model": "#3FBF9B", "router": "#4FB3E8"}
NAMES = {"server": "GPU server", "linux": "Linux", "engine": "Engine", "model": "Model", "router": "Router"}
COIN, ALARM = "#FFD75F", "#FF6B6B"
SHORT = {"without-router": "no router", "with-router": "router"}

WIDTH, HEIGHT = 38, 36  # pixels. One character shows two of them, one above the other
CENTER = WIDTH // 2
# How the stack is drawn: half a layer's width, its thickness, from layer to layer, and the middle of the lowest layer.
Shape = namedtuple("Shape", "half thick step floor")
BIG = Shape(13, 3, 5, 25)
SMALL = Shape(9, 2, 3, 13)  # during the tests, to make room for the people
QUIET_S = 45  # without a new reply, before we say so
FALL_S, LEAVE_S, COIN_S, LINGER_S, WALK_S, SHRINK_S = 0.5, 0.6, 0.9, 1.5, 0.7, 0.4
MAX_BUBBLES = 9  # more would hide the people
NEEDS = (80, 23)  # columns and rows

# One picture per layer, seen on top of it. "#" is dark and "o" is light. Two pictures take turns.
ICONS = {
    "server": (("#o#...#o#", "ooo...ooo", "#o#...#o#"), ("o#o...o#o", "#o#...#o#", "o#o...o#o")),
    "linux": ((".###.", ".#.#.", "#####", "##o##", "#####"),),
    "engine": (("...ooo...", "...ooo...", "###...###", "###...###"),),
    "model": (("#...o...#", ".#.#.#.#.", "..o...o.."), ("o...#...o", ".#.#.#.#.", "..#...#..")),
    "router": (("....o....", "ooooooooo", "o...o...o"), ("....#....", "ooooooooo", "#...#...#")),
    "face": (("..#...#..", ".........", "..#####.."), ("..#...#..", "...###...", "...###...")),  # the server, talking
}
# From large to small: a head, a shirt and legs.
PEOPLE = ((".ooo.", ".ooo.", "#####", "o###o", ".|.|.", ".|.|."), (".o.", "###", "|.|"), ("o", "#"))
SKIN = ("#F2C9A1", "#C98E62", "#8A5A3C", "#E8B083", "#5F3D2A")
SHIRTS = ("#E9814A", "#F0B443", "#4FB3E8", "#F58F84", "#C9D6DF", "#A9C85A", "#B48CF0")
BUBBLES = (("ooooooo", "o*o*o*o", "ooooooo", ".oo...."), ("ooo", "o*o", "o.."))
FONT = {
    "S": ("####", "#...", "####", "...#", "####"),
    "U": ("#..#", "#..#", "#..#", "#..#", "####"),
    "P": ("####", "#..#", "####", "#...", "#..."),
    "E": ("####", "#...", "###.", "#...", "####"),
    "R": ("####", "#..#", "###.", "#..#", "#..#"),
    "L": ("#...", "#...", "#...", "#...", "####"),
    "O": ("####", "#..#", "#..#", "#..#", "####"),
    "C": ("####", "#...", "#...", "#...", "####"),
    "A": ("####", "#..#", "####", "#..#", "#..#"),
    " ": ("..", "..", "..", "..", ".."),
}


# ---- pixels ----


@cache
def rgb(color):
    return tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))


@lru_cache(maxsize=4096)
def mix(color, other, share):
    return "#" + "".join(
        f"{round(a * (1 - share) + b * share):02X}" for a, b in zip(rgb(color), rgb(other), strict=True)
    )


@lru_cache(maxsize=4096)
def two_pixels(top, bottom):
    return Style(color=top, bgcolor=bottom)


class Canvas:
    def __init__(self, width, height, back):
        self.width, self.height = width, height
        self.rows = [[back] * width for _ in range(height)]

    def dot(self, x, y, color):
        x, y = round(x), round(y)
        if 0 <= x < self.width and 0 <= y < self.height:
            self.rows[y][x] = color

    def picture(self, x, y, rows, colors):
        """Draw rows of characters with their middle at x, y. A character without a color is see-through."""
        for j, row in enumerate(rows):
            for i, character in enumerate(row):
                if character in colors:
                    self.dot(x + i - len(row) // 2, y + j - len(rows) // 2, colors[character])

    def __rich_console__(self, console, options):
        for top, bottom in zip(self.rows[::2], self.rows[1::2], strict=True):
            for a, b in zip(top, bottom, strict=True):
                yield Segment("▀", two_pixels(a, b))
            yield Segment.line()

    def __rich_measure__(self, console, options):
        return Measurement(self.width, self.width)


def has_pixels(console):
    return console.color_system in ("256", "truecolor", "windows") and not console.no_color


def title(console):
    """The name in big letters, in the colors of the layers."""
    letters = [FONT[letter] for letter in "SUPER LOCAL"]
    rows = [".".join(letter[y] for letter in letters) for y in range(5)] + ["." * 80]
    width = len(rows[0])
    if not has_pixels(console) or console.width < width + 4:
        return Text("\nSUPER LOCAL\n", "bold")
    text, colors = Text("\n"), list(COLORS.values())
    for y in (0, 2, 4):
        text.append("  ")
        for x in range(width):
            place = x / width * (len(colors) - 1)
            color = mix(colors[int(place)], colors[int(place) + 1], round(place % 1, 1))
            pair = rows[y][x] + rows[y + 1][x]
            text.append({"##": "█", "#.": "▀", ".#": "▄", "..": " "}[pair], color)
        text.append("\n")
    text.append("  Build it, load it, measure it, delete it.\n", "dim")
    return text


# ---- the game ----


class Game(Plain):
    def __init__(self, console, clock=time.time):
        self.console, self.clock = console, clock
        self.info, self.most = None, 0
        self.config, self.parts = None, []
        self.landed, self.leaving = {}, {}  # layer: when
        self.text, self.words, self.failed = "", "", False
        self.tests, self.test_number = 0, 0
        self.label, self.workload, self.folder, self.level = None, None, None, 0
        self.rows = []  # (configuration, test, result of one level)
        self.answered, self.seen, self.coins = 0, 0, []
        self.crowd, self.moved_in, self.resized = 0, 0, None  # who was here before the last step, and since when
        self.moved = 0  # when the last reply came in
        self.delete_started = self.gone = self.cost = None
        self.farewell = False  # whether there was a machine to say goodbye to

    @contextlib.contextmanager
    def running(self, stack, configs, workloads):
        self.info = stack.info
        self.most = guard.ledger()[stack.info["run"]]
        plain = [w for w in workloads if w != "router"]
        for config in map(guard.configuration, configs):
            self.config = self.config or config
            self.tests += len(plain) + 2 * bool(config.get("router") and "router" in workloads)
        self.has_router = "router" in workloads
        self.serving(self.config)
        with Live(self, console=self.console, refresh_per_second=10, transient=True):
            yield
            if self.farewell:
                time.sleep(LINGER_S)  # everything is deleted: a moment to see it go

    # ---- what the run tells us ----

    def note(self, text):
        self.text, self.words = text, ""

    def problem(self, text):
        self.failed = True
        self.console.print(Text(f"✗ {text}", ALARM))

    def tail(self, text):
        self.words = "".join(c for c in text if c.isprintable())

    def serving(self, config):
        self.config = config
        ours = {"linux": config["machine"]["provider"] != "runpod", "router": config.get("router") and self.has_router}
        self.parts = [name for name in COLORS if ours.get(name, True)]

    def layer(self, name, up=True):
        if up and name not in self.landed:
            self.leaving.pop(name, None)
            self.landed[name] = self.clock()
        elif not up:
            self.stop_testing()
            for part in ("engine", "model") if name == "model" else (name,):  # they are one program
                if self.landed.pop(part, None):
                    self.leaving[part] = self.clock()

    def stop_testing(self):
        if self.label:
            self.label, self.resized = None, self.clock()

    def testing(self, label, workload, folder):
        self.workload, self.folder, self.level = workload, folder, 0
        self.seen, self.moved = 0, self.clock()
        self.test_number += 1
        if not self.label:
            self.resized = self.clock()
        self.crowd, self.moved_in = 0, self.clock()
        self.label = label
        self.note("Sending requests")

    def measured(self, level):
        self.rows.append((self.config["name"], self.label, level))
        self.collect(level["requests"])
        self.answered += level["requests"]
        self.seen, self.moved = 0, self.clock()
        self.crowd, self.moved_in = level["users"], self.clock()
        self.level += 1

    def deleting(self, text):
        self.stop_testing()
        self.delete_started = self.clock()
        self.note(text)

    def deleted(self, cost):
        self.cost, self.gone, self.farewell = cost, self.clock(), "server" in self.landed
        self.landed.clear()
        self.note("Deleted. The provider lists nothing left")

    # ---- state ----

    def users(self):
        """How many users the running step has. 0 if no step is running."""
        if not self.label or self.level >= len(self.workload["users"]):
            return 0
        levels = [row[2] for row in self.rows[len(self.rows) - self.level :]]
        return self.workload["users"][self.level] if not levels or goes_on(self.workload, levels) else 0

    def progress(self):
        """Finished requests of the running step, from the file EvalScope writes each second. None while warming up."""
        users = self.users()
        if not users:
            return None
        with contextlib.suppress(OSError, ValueError, KeyError, sqlite3.Error):
            for path in (self.folder / f"users-{users}").glob("*/progress.json"):
                if self.workload["kind"] == "jobs":
                    return steps_done(path.parent)
                return json.loads(path.read_text())["processed_count"]
        return None

    def collect(self, count):
        """One coin for each newly finished request, as many as fit."""
        now = self.clock()
        self.coins = [c for c in self.coins if now - c[0] < COIN_S]
        for i in range(min(count - self.seen, 8)):
            self.coins.append((now + i * 0.08, (i * 7 + count * 3) % 15 - 7))
        if count > self.seen:
            self.seen, self.moved = count, now

    # ---- drawing ----

    def __rich__(self):
        """Drawing must never get in the way of the run, least of all of deleting the machine."""
        try:
            return self.picture()
        except Exception as error:
            return Text(f"{self.text} (no picture: {type(error).__name__})")

    def picture(self):
        done = self.progress()
        if done is not None:
            self.collect(done)
        body = Group(*self.stack_lines(), Text(), *self.test_lines(done))
        if has_pixels(self.console) and self.console.width >= NEEDS[0] and self.console.height >= NEEDS[1]:
            grid = Table.grid(padding=0)
            grid.add_column(width=WIDTH)
            grid.add_column(width=2)
            grid.add_column(width=36)
            grid.add_row(self.scene(), "", body)
            body = grid
        color = ALARM if self.failed else COLORS["model"]
        name = Text(f" {self.config['name']} ", f"bold {INK}")
        return Panel(
            Group(body, *self.footer()),
            title=name,
            border_style=color,
            style=f"{INK} on {BACK}" if has_pixels(self.console) else "",
            width=min(NEEDS[0], self.console.width),
            box=box.HEAVY,
        )

    def scene(self):
        now = self.clock()
        canvas = Canvas(WIDTH, HEIGHT, BACK)
        for i in range(16):
            twinkle = 0.12 + 0.25 * (math.sin(now * (0.7 + i % 5 * 0.3) + i) > 0.3)
            canvas.dot((i * 17 + 3) % WIDTH, (i * 11 + 2) % (HEIGHT - 8), mix(BACK, INK, twinkle))
        shape = self.shape(now)
        spots = {name: shape.floor - i * shape.step for i, name in enumerate(self.parts)}
        up = [name for name in self.parts if name in self.landed]
        self.draw_next(canvas, now, shape, spots, up)
        for name in self.parts:
            if name in up:
                self.draw_landed(canvas, now, shape, name, spots[name], last=name == up[-1])
            elif name in self.leaving and (age := now - self.leaving[name]) < LEAVE_S:
                slab(canvas, shape, spots[name] - 50 * (age / LEAVE_S) ** 2, COLORS[name], name, now)
        top = min((spots[name] for name in up), default=shape.floor)
        if users := self.users():
            self.draw_crowd(canvas, now, top, users)
        for born, side in self.coins:
            if 0 <= (age := now - born) < COIN_S:
                x, y = CENTER + side * (0.4 + age), top - 3 - 22 * age + 14 * age * age
                canvas.picture(x, y, ("oo", "oo"), {"o": COIN if int(age * 12) % 3 else INK})
        if self.farewell:
            self.draw_farewell(canvas, now)
        return canvas

    def shape(self, now):
        """The stack shrinks when the tests begin, and grows back after them."""
        small = SMALL._replace(step=2) if len(self.parts) > 4 else SMALL
        before, after = (BIG, small) if self.label else (small, BIG)
        if not self.resized:
            return BIG
        share = min(1, (now - self.resized) / SHRINK_S)
        return Shape(*(round(a + (b - a) * share) for a, b in zip(before, after, strict=True)))

    def draw_landed(self, canvas, now, shape, name, y, last):
        age, color = now - self.landed[name], COLORS[name]
        if age < FALL_S:
            y -= 40 * (1 - (age / FALL_S) ** 2)
        elif age < FALL_S + 0.15:
            y -= 1  # a small bounce
        if self.delete_started and int(now * 3) % 2:
            color = mix(color, ALARM, 0.7)
        icon = "face" if self.label else name
        slab(canvas, shape, y, color, icon if last else None, now)
        if FALL_S <= age < FALL_S + 0.5:
            spread = (age - FALL_S) * 16
            for i in (-1, 1):
                for j in range(3):
                    canvas.dot(
                        CENTER + i * (shape.half + spread - j * 2), y + 2 - j * spread / 5, mix(COLORS[name], INK, 0.5)
                    )

    def draw_next(self, canvas, now, shape, spots, up):
        """The outline of the layer that is being built now."""
        waiting = [name for name in self.parts if name not in self.landed]
        if not waiting or self.delete_started or self.label:
            return
        y, color = spots[waiting[0]] - (2 if up else 0), COLORS[waiting[0]]
        for x in range(-shape.half, shape.half + 1):
            rise = (shape.half - abs(x)) // 2
            for row in (y - rise, y + rise):
                if (x + int(now * 8)) % 4 < 2:
                    canvas.dot(CENTER + x, row, mix(color, INK, 0.2))

    def draw_crowd(self, canvas, now, top, users):
        """One person per user at once, and their messages to the server and back."""
        people = places(users)
        size = 0 if users <= 4 else 1 if users <= 32 else 2
        for i, (x, y) in enumerate(people):
            colors = {"o": SKIN[i * 5 % len(SKIN)], "#": SHIRTS[i * 3 % len(SHIRTS)], "|": "#5B7178"}
            if i >= self.crowd:  # new here: walks in from the side
                x += (WIDTH if x >= CENTER else -WIDTH) * max(0, 1 - (now - self.moved_in) / WALK_S - i % 4 * 0.1)
            hop = math.sin(now * (4 + i % 3) + i * 1.7) > 0.75
            canvas.picture(x, y - hop, PEOPLE[size], colors)
        # While warming up only one request is sent, so only one person talks.
        talking = min(users, MAX_BUBBLES) if self.progress() is not None else 1
        for i in range(talking):
            trip = now * 0.55 + i * 0.61803
            x, y = people[(int(trip) * 7 + i * max(1, users // talking)) % users]
            way = trip % 1
            asks = way < 0.5
            part = way * 2 if asks else 2 - way * 2  # 0 at the person, 1 at the server
            part = part * part * (3 - 2 * part)
            side = 1 if i % 2 else -1
            fly_x = x + (CENTER + side * 11 - x) * part + side * 3 * math.sin(part * math.pi)
            fly_y = y - 5 + (top - y + 5) * part
            dots = "#" if int(now * 6 + i) % 2 else "o"
            bubble = [row.replace("*", dots) for row in BUBBLES[0 if users <= 4 else 1]]
            back = COLORS["router"] if asks else COLORS["model"]
            canvas.picture(fly_x, fly_y, bubble, {"o": mix(back, INK, 0.55), "#": mix(back, BACK, 0.6)})

    def draw_farewell(self, canvas, now):
        age = now - self.gone
        for i in range(40):
            speed, angle = 8 + i * 7 % 17, i * 2.4
            x = CENTER + math.cos(angle) * speed * age * 1.3
            y = BIG.floor - 4 + math.sin(angle) * speed * age + 10 * age * age
            if age < 1.2:
                canvas.dot(x, y, mix(list(COLORS.values())[i % 5], BACK, round(min(age / 1.2, 1), 1)))

    def stack_lines(self):
        machine, engine = self.config["machine"], guard.pick("engines", self.config["engine"])
        provider = machine["provider"].capitalize()
        details = {
            "server": f"{machine['gpu']}, {provider}",
            "linux": "locked down" if "linux" in self.parts else f"{provider}'s, not ours",
            "engine": f"{self.config['engine']} {engine['version']}",
            "model": self.config["model"]["name"],
            "router": "LiteLLM" if "router" in self.parts else "not in this test",
        }
        waiting = [name for name in self.parts if name not in self.landed]
        for name in reversed(COLORS):
            line, on = Text(no_wrap=True, overflow="crop"), name in self.landed
            building = waiting[:1] == [name] and not self.delete_started and not self.label
            mark = "■" if on else "◆" if building and int(self.clock() * 3) % 2 else "·"
            line.append(f"{mark} ", COLORS[name] if on or building else DIM)
            line.append(f"{NAMES[name]:<12}", f"bold {COLORS[name]}" if on else INK if name in self.parts else DIM)
            line.append(details[name][:22], INK if on else DIM)
            yield line

    def test_lines(self, done):
        """12 lines: the running test, then the speed of the last ones."""
        lines = []
        if self.label:
            lines.append(
                Text.assemble(
                    (f"TEST {self.test_number}/{self.tests} ", f"bold {COIN}"),
                    (self.label.upper(), f"bold {INK}"),
                )
            )
            users, total = self.users(), len(self.workload["users"])
            if users:
                requests = self.workload["requests"][self.level]
                plural = "s" if users > 1 else ""
                step = f"LEVEL {self.level + 1}/{total}  " if total > 1 else ""
                lines.append(Text(f"{step}{users} user{plural} at once", INK))
                if done is None:
                    lines.append(Text("warming up", DIM))
                else:
                    lines.append(bar(done / requests, 20, COIN).append(f" {done}/{requests} replies", INK))
                if (quiet := self.clock() - self.moved) >= QUIET_S:
                    lines.append(Text(f"no new reply for {quiet:.0f} s", ALARM))
            else:
                lines += [Text("finished", DIM), Text()]
        else:
            lines.append(Text() if self.rows else Text("Tests start when the model answers", DIM))
        lines += [Text()] * (4 - len(lines))
        shown = [r for r in list(self.rows) if r[0] == self.config["name"]][-7:]
        if shown:
            lines.append(Text("SPEED, all users together", DIM))
        fastest = max((r[2]["total_tokens_per_s"] for r in shown), default=0) or 1
        for _, label, level in shown:
            speed, fine = level["total_tokens_per_s"], good(label, level)
            problem = "fail" if label == "agents" else "slow"
            line = Text(f"{row_name(label, level)[:15]:<15}", INK)
            line.append(bar(speed / fastest, 9, COLORS["model"] if fine else ALARM))
            line.append(f"{speed:>5.0f} tok/s" if fine else f"{speed:>5.0f} {problem}", INK if fine else ALARM)
            lines.append(line)
        return lines + [Text()] * (12 - len(lines))

    def footer(self):
        now = self.gone or self.clock()
        spin = " " if self.gone else "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[int(self.clock() * 10) % 10]
        width = min(NEEDS[0], self.console.width) - 6
        status = Text(f"{spin} {self.text}", f"bold {COLORS['linux']}", no_wrap=True, overflow="ellipsis")
        if self.words:
            status.append(f"  {self.words}", f"not bold {DIM}")
        status.truncate(width, overflow="ellipsis")
        seconds = int(now - self.info["started"])
        cost = self.cost if self.cost is not None else self.info["usd_per_hour"] * seconds / 3600
        ends = time.strftime("%H:%M", time.localtime(self.info["deadline"]))
        numbers = Text(no_wrap=True, overflow="crop")
        for name, value in (
            ("TIME", f"{seconds // 60:02}:{seconds % 60:02}"),
            ("ENDS BY", ends),
            ("COST", f"~${cost:.2f} of max ${self.most:.2f}"),
            ("REPLIES", str(self.answered + self.seen)),
        ):
            numbers.append(f"{name} ", DIM).append(f"{value}   ", f"bold {INK}")
        return status, numbers

    # ---- after the run ----

    def agents(self, name):
        """Agents get a table of their own: nobody waits for their first word, but failed steps matter."""
        levels = [level for config, label, level in self.rows if (config, label) == (name, "agents")]
        if not levels:
            return
        table = Table(box=box.SIMPLE_HEAD, header_style="dim", pad_edge=False)
        for heading in ("Agents at once", "Steps an hour, all", "One step takes", "Failed steps"):
            table.add_column(heading, justify="right")
        for s in levels:
            table.add_row(str(s["users"]), report.steps_an_hour(s), report.seconds(s["latency_s_p50"]), failures(s))
        config = guard.configuration(name)
        result = {"workloads": {"agents": levels}, "context_tokens": context_tokens(config)}
        self.console.print(Text("Agents at work", f"bold {COLORS['server']}"))
        self.console.print(table)
        self.console.print(Text(f"{report.agents_story(result, config)}\n"))

    def summary(self):
        for config in dict.fromkeys(row[0] for row in self.rows):
            table = Table(box=box.SIMPLE_HEAD, header_style="dim", pad_edge=False)
            for heading in ("Test", "Users at once", "First word", "Tokens/s, all", "Failed", "Fast enough"):
                table.add_column(heading, justify="left" if heading == "Test" else "right")
            for name, label, level in self.rows:
                if name != config or label == "agents":
                    continue
                first, share = level["first_token_s_p50"], level["within_limits"]
                table.add_row(
                    label,
                    str(level["users"]),
                    "no reply" if first is None else f"{first:.2f} s",
                    f"{level['total_tokens_per_s']:.0f}",
                    failures(level),
                    Text(f"{share:.0%} of replies", COLORS["model"] if good(label, level) else ALARM),
                )
            self.console.print(Text(f"\n{config}", f"bold {COLORS['server']}"))
            self.console.print(table)
            self.agents(config)
        if self.failed:
            self.console.print(Text("✗ The run did not finish. The reason is above.", f"bold {ALARM}"))
        else:
            self.console.print(Text("★ Stack complete.", f"bold {COIN}"))
        self.console.print(
            f"[bold {COLORS['model']}]✓[/] The provider lists nothing left running. "
            f"Estimated cost [bold]${self.cost:.2f}[/]."
        )


def failures(level):
    return Text(f"{level['failed']} of {level['requests']}", ALARM if level["failed"] else COLORS["model"])


def row_name(label, level):
    return f"{SHORT.get(label, label)} {level['users']}" if level["users"] > 1 or label in SHORT else label


def bar(share, width, color):
    filled = round(min(max(share, 0), 1) * width)
    return Text("━" * filled, color).append("━" * (width - filled), mix(BACK, INK, 0.15))


def places(users):
    """Where that many people stand, below the stack: up to 32 have room for arms and legs, 64 do not."""
    wide, high, row = (9, 8, 4) if users <= 4 else (4, 4, 9) if users <= 32 else (2, 3, 16)
    rows = [min(row, users - start) for start in range(0, users, row)]
    bottom = HEIGHT - 3 if users <= 32 else HEIGHT - 2
    return [
        (CENTER + round((i - (count - 1) / 2) * wide), bottom - high * line)
        for line, count in enumerate(rows)
        for i in range(count)
    ]


def slab(canvas, shape, y, color, icon, now):
    """One layer, seen from above at an angle, with the middle of its top at height y."""
    left, right, edge = mix(color, "#000000", 0.25), mix(color, "#000000", 0.45), mix(color, "#FFFFFF", 0.4)
    for x in range(-shape.half, shape.half + 1):
        rise = (shape.half - abs(x)) // 2
        for row in range(-rise, rise + 1):
            canvas.dot(CENTER + x, y + row, color)
        canvas.dot(CENTER + x, y + rise, edge)
        for row in range(1, shape.thick + 1):
            canvas.dot(CENTER + x, y + rise + row, left if x < 0 else right)
    if icon:
        pictures = ICONS[icon]
        colors = {"#": mix(color, "#08171C", 0.75), "o": mix(color, "#FFFFFF", 0.7)}
        canvas.picture(CENTER, y - (2 if icon == "linux" else 0), pictures[int(now * 5) % len(pictures)], colors)
