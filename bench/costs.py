"""What strength costs: open models on a GPU we rented, beside models that a company runs for you.

The unit is one step of an agent, with the length we measured in our own test (config/workloads.json, `agents`). A rented
server costs the same day and night, so its price for a step depends on how busy it is. Everything here is calculated from
the results, config/published.json and Arena's count of confirmed tasks in config/open-models.json.
"""

import html
import math

from . import report

STEPS = 1000  # we show the cost of this many


def rented(columns):
    """For each open model we tested with agents, the server where a step costs least. The cheapest first."""
    best = {}
    for c, slug in columns:
        level = report.most_agents(c.result)
        if not level or level.get("cached_tokens") is None:
            continue
        a_month = level["requests_per_s"] * 3600 * report.HOURS_PER_MONTH
        found = {
            "model": c.model["name"],
            "gpu": c.machine["gpu"],
            "slug": slug,
            "level": level,
            "one_agent": c.result["workloads"]["agents"][0]["requests_per_s"] * 3600 * report.HOURS_PER_MONTH,
            "monthly": c.monthly,
            "capacity": a_month,
            "usd": c.monthly / a_month * STEPS,
        }
        if found["model"] not in best or found["usd"] < best[found["model"]]["usd"]:
            best[found["model"]] = found
    return sorted(best.values(), key=lambda r: r["usd"])


def step_price(price, level):
    """Dollars for STEPS steps as long as ours. Without a price for text read again, it costs as much as new text."""
    new, again = level["input_tokens"] - level["cached_tokens"], level["cached_tokens"]
    first = price["usd_per_million_input"]
    return (
        new * price.get("usd_per_million_cache_write", first)
        + again * price.get("usd_per_million_cached", first)
        + level["output_tokens"] * price["usd_per_million_output"]
    ) * (STEPS / 1e6)


def services(published, level, finished):
    """The cheapest seller of each model that has a public count of confirmed tasks. The cheapest first."""
    best = {}
    for p in published["prices"]:
        model, usd = p.get("same_as", p["model"]), step_price(p, level)
        if model in finished and (model not in best or usd < best[model]["usd"]):
            best[model] = {"model": model, "seller": p["seller"], "usd": usd, "open": "same_as" in p, "price": p}
    return sorted(best.values(), key=lambda s: s["usd"])


def turn(server, service):
    """From how many steps a month the rented server costs less than the service. None if never, even when always busy."""
    steps = server["monthly"] / service["usd"] * STEPS
    return steps if steps < server["capacity"] else None


# ---- the chart ----


def signed(number):
    return f"+{number}" if number > 0 else f"\u2212{-number}" if number else "0"


def place(points, size, taken):
    """Where each name goes: the first free spot beside its dot, or farther away with a thin line to it. `size` is the width
    and height of the picture, and `taken` the boxes that no name may cover."""
    taken, out = list(taken), []

    def leader(x, y, box):
        """Points on the line from a dot to a name that is far from it."""
        end = box[1] if box[1] > y else box[3]
        if abs(end - y) < 26:
            return []
        across = (box[0] + box[2]) / 2 - x
        return [(x + across * i / 10, y + (end - y) * i / 10) for i in range(11)]

    for x, y, lines in points:
        wide, tall = max(len(line) for line in lines) * 7.6, 16 * len(lines)
        spots = [(x + 13, y + d - tall / 2, "start") for d in (0, -14, 14, -26, 26)]
        spots[1:1] = [(x - 13 - wide, y - tall / 2, "end")]
        spots += [(x - 13 - wide, y + d - tall / 2, "end") for d in (-14, 14, -26, 26)]
        for up in (13, 34, 56, 78, 100, 122):
            for d in (0, 34, -34, 68, -68):
                spots += [(x - wide / 2 + d, y - up - tall, "middle"), (x - wide / 2 + d, y + up, "middle")]

        def box(spot, wide=wide, tall=tall):
            return (spot[0], spot[1], spot[0] + wide, spot[1] + tall)

        def clash(spot, x=x, y=y, taken=taken):
            left, top, right, bottom = this = box(spot)
            hits = sum(left < t[2] and t[0] < right and top < t[3] and t[1] < bottom for t in taken)
            line = leader(x, y, this)[3:]
            hits += sum(
                t[0] < px < t[2] and t[1] < py < t[3]
                for px, py in line
                for t in taken
                if min(t[2] - t[0], t[3] - t[1]) > 6
            )
            return hits + 10 * (left < 48 or top < 0 or right > size[0] or bottom > size[1])

        spot = min(spots, key=clash)
        this, line = box(spot), leader(x, y, box(spot))
        taken = [*taken, this, *((px - 1, py - 1, px + 1, py + 1) for px, py in line)]
        at = {"start": this[0], "end": this[2], "middle": (this[0] + this[2]) / 2}[spot[2]]
        path = f"M{line[2][0]:.1f} {line[2][1]:.1f}L{line[-1][0]:.1f} {line[-1][1]:.1f}" if line else ""
        out.append((at, this[1] + 13, spot[2], path))
    return out


def scatter(points, *, wide, tall, steps, prices, marks, compare):
    """Cost to the right on a scale where each step multiplies, confirmed tasks upward, both with their numbers.

    `marks` are the `prices` that get a number. `points`: lines (the name), usd, low, score, high (tasks out of 100), kind
    (a class in style.css), and `idle`, the cost of a rented server that is busy only a tenth of the time."""
    left, right, top, bottom = 44, 26, 16, 62
    first, last = math.log10(prices[0]), math.log10(prices[-1])

    def x(usd):
        return left + (math.log10(usd) - first) / (last - first) * (wide - left - right)

    def y(tasks):
        return tall - bottom - (tasks - steps[0]) / (steps[-1] - steps[0]) * (tall - top - bottom)

    out = [
        f'<svg class="scatter" viewBox="0 0 {wide} {tall}" role="img" aria-label="Cost of {STEPS:,} agent steps beside the '
        'tasks that users confirmed for each model. The table below has the same numbers.">'
    ]
    for t in steps:
        out.append(f'<path class="{"zero" if t == 0 else "grid"}" d="M{left} {y(t):.1f}H{wide - right}"/>')
        out.append(f'<text x="{left - 8}" y="{y(t) + 5:.1f}" text-anchor="end">{signed(t)}</text>')
    for usd in marks:
        out.append(f'<path class="grid" d="M{x(usd):.1f} {top}V{tall - bottom}"/>')
        out.append(f'<text x="{x(usd):.1f}" y="{tall - bottom + 20}" text-anchor="middle">${usd:g}</text>')
    out.append(
        f'<text x="{(left + wide - right) / 2:.0f}" y="{tall - 12}" text-anchor="middle">Cost of {STEPS:,} agent steps</text>'
    )
    names, taken = [], [(left, y(0) - 2, wide, y(0) + 2)]
    for p in points:
        at = x(p["usd"]), y(p["score"])
        taken.append((at[0] - 9, at[1] - 9, at[0] + 9, at[1] + 9))
        taken.append((at[0] - 1, y(p["high"]), at[0] + 1, y(p["low"])))
        names.append((*at, p["lines"]))
        if p.get("idle"):
            taken.append((at[0], at[1] - 3, x(p["idle"]) + 9, at[1] + 3))
            names.append((x(p["idle"]), at[1], ["busy 10%"]))
    spots = place(names, (wide, tall - bottom), taken)
    out.append(f'<path class="leader" d="{"".join(spot[3] for spot in spots)}"/>')
    spots = iter(spots)
    for p in points:
        cx, cy = x(p["usd"]), y(p["score"])
        says = f"{' '.join(p['lines'])}: ${p['usd']:.2f}, {signed(round(p['score']))} tasks against {compare}"
        shape = f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6.5"/>'
        if p.get("idle"):
            far = x(p["idle"])
            out.append(
                f'<g class="{p["kind"]}"><path class="tail" d="M{cx:.1f} {cy:.1f}H{far:.1f}"/>'
                f'<path class="hollow" d="M{far:.1f} {cy - 8:.1f}l8 8l-8 8l-8 -8z"/></g>'
            )
            shape = f'<path d="M{cx:.1f} {cy - 9:.1f}l9 9l-9 9l-9 -9z"/>'
        out.append(
            f'<g class="{p["kind"]}"><title>{html.escape(says)}</title>'
            f'<path class="margin" d="M{cx:.1f} {y(p["low"]):.1f}V{y(p["high"]):.1f}"/>{shape}</g>'
        )
        for lines in [p["lines"], ["busy 10%"]] if p.get("idle") else [p["lines"]]:
            tx, ty, side, _ = next(spots)
            text = "".join(
                f'<tspan x="{tx:.1f}" dy="{16 if i else 0}">{html.escape(line)}</tspan>' for i, line in enumerate(lines)
            )
            out.append(f'<text class="name" y="{ty:.1f}" text-anchor="{side}">{text}</text>')
    return "".join([*out, "</svg>"])
