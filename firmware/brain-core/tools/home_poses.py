"""Sandy's poses for the robot: writes the C tables of `sandy_home_rig.c` from the one table the
app reads too (`ios/SandyApp/Resources/sandy_poses.json`). The build runs it (main/CMakeLists.txt),
so the robot has no copy of the numbers to keep in step.

    python3 home_poses.py <sandy_poses.json> <out folder>
"""
import json
import math
import re
import sys
from pathlib import Path

# What a beat may set besides a control: which thing, how fast, and what happens once.
WHICH = {"place": "places", "prop": "props", "sign": "signs", "hat": "hats", "draw": "drawings"}
ONCE = ["hz", "hop", "thump", "spin"]
SHAKES = ["bounce", "shake"]   # quick movements of all of her, not of a control


def _name(word):
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", word).upper()


def _float(v):
    return f"{float(v):.6g}f" if "." in f"{float(v):.6g}" or "e" in f"{float(v):.6g}" else f"{float(v):.6g}.f"


class Tables:
    def __init__(self, table):
        self.t = table
        rest = table["rest"]
        self.controls = [k for k, v in rest.items() if isinstance(v, (int, float))]
        self.controls += [f"{hand}{i}" for hand in "LR" for i in range(3)]
        self.keys = self.controls + list(WHICH) + ONCE + SHAKES
        self.ids = {w: {"": 0, "none": 0, **self._ids(w)} for w in WHICH}
        self.sets, self.beats, self.waves = [], [], []

    def _ids(self, which):
        group = self.t[WHICH[which]]
        if which in ("place", "draw"):   # they have no numbers of their own; "" is 0 for a drawing
            return {n: i + (which == "draw") for i, n in enumerate(group)}
        return group

    def key(self, word):
        return "HK_" + _name(word)

    def change(self, change):
        first = len(self.sets)
        for k, v in change.items():
            if k in WHICH:
                self.sets.append((self.key(k), self.ids[k][v]))
            elif isinstance(v, list):
                self.sets += [(self.key(f"{k}{i}"), x) for i, x in enumerate(v)]
            else:
                if k not in self.keys:
                    raise SystemExit(f"sandy_poses.json: the robot has no control called {k}")
                self.sets.append((self.key(k), v))
        return first, len(self.sets) - first

    def wave_run(self, waves):
        first = len(self.waves)
        self.waves += [(self.key(k), a, hz, phase) for k, a, hz, phase in waves]
        return first, len(waves)

    def act(self, name, act):
        pose = self.change(act.get("pose", {}))
        first = len(self.beats)
        for beat in act["beats"]:
            self.beats.append((beat["at"], *self.change(beat["set"])))
        span = lambda k: "{" + ", ".join(_float(v) for v in act.get(k, [0, 0])) + "}"  # noqa: E731
        waves = self.wave_run(act.get("waves", self.t["breath"]))   # without waves of its own: she breathes
        buzz = self.wave_run(act.get("buzz", []))
        return (f'    {{"{name}", {_float(act["hz"])}, {_float(act.get("len", 0))}, {_float(act.get("back", -1))}, '
                f'{span("loop")}, {span("hold")}, {span("quick")}, {int(bool(act.get("talks")))}, '
                f'{{{pose[0]}, {pose[1]}}}, {{{first}, {len(self.beats) - first}}}, '
                f'{{{waves[0]}, {waves[1]}}}, {{{buzz[0]}, {buzz[1]}}}}},')

    def drawings(self):
        points, runs = [], []
        for line in self.t["drawings"].values():
            far = sum(math.dist(a[:2], b[:2]) for a, b in zip(line, line[1:]))
            runs.append(f"    {{{len(points)}, {len(line)}, {_float(far)}}},")
            points += line
        return points, runs


def header(t):
    lines = ["// Written by tools/home_poses.py from sandy_poses.json at build time.", "#pragma once", ""]
    lines += ["enum {", *(f"    {t.key(k)}," for k in t.keys), "    HK_COUNT,",
              f"    HOME_CONTROLS = {len(t.controls)},", "};"]
    for which in ("prop", "sign", "hat"):
        group = t.t[WHICH[which]]
        lines += ["enum {", *(f"    {which.upper()}_{_name(n)} = {i}," for n, i in group.items()), "};"]
    for kind in ("moods", "moves", "scenes"):
        names = list(t.t[kind])
        base = len(t.t["moves"]) if kind == "scenes" else 0   # one table holds moves, then scenes
        start = "HOME_MOOD_" if kind == "moods" else "HOME_PLAY_"
        lines += ["enum {", *(f"    {start}{_name(n)} = {i + base}," for i, n in enumerate(names)), "};"]
    lines += [f"#define HOME_MOODS {len(t.t['moods'])}",
              f"#define HOME_PLAYS {len(t.t['moves']) + len(t.t['scenes'])}", ""]
    return "\n".join(lines)


def tables(t):
    rest, speeds = t.t["rest"], t.t["speeds"]
    moods = [t.act(n, a) for n, a in t.t["moods"].items()]
    plays = [t.act(n, a) for kind in ("moves", "scenes") for n, a in t.t[kind].items()]
    points, runs = t.drawings()

    def row(kind, name, values, wrap=8):
        body = [", ".join(values[i:i + wrap]) for i in range(0, len(values), wrap)]
        return [f"static const {kind} {name}[] = {{", *(f"    {b}," for b in body), "};"]

    at_rest = [rest[k] if k in rest else rest[k[0]][int(k[1])] for k in t.controls]
    out = ["// Written by tools/home_poses.py from sandy_poses.json at build time."]
    out += row("float", "REST", [_float(v) for v in at_rest])
    out += row("float", "SPEED", [_float(speeds.get(k, 0)) for k in t.controls])   # 0: the act's own
    out += row("uint8_t", "UNIT", [t.key(k) for k in t.t["unit"]], 6)
    out += row("float", "PLACES", ["{" + ", ".join(map(_float, p)) + "}" for p in t.t["places"].values()], 4)
    out += row("home_set_t", "SETS", [f"{{{_float(v)}, {k}}}" for k, v in t.sets], 5)
    out += row("home_beat_t", "BEATS", [f"{{{_float(at)}, {a}, {n}}}" for at, a, n in t.beats], 6)
    out += row("home_wave_t", "WAVES", [f"{{{_float(a)}, {_float(h)}, {_float(p)}, {k}}}" for k, a, h, p in t.waves], 4)
    out += ["static const home_act_t MOODS[] = {", *moods, "};"]
    out += ["static const home_act_t PLAYS[] = {", *plays, "};"]
    out += row("home_point_t", "POINTS", [f"{{{_float(x)}, {_float(y)}, {int(p)}}}" for x, y, p in points], 4)
    out += ["static const home_drawing_t DRAWINGS[] = {", *runs, "};", ""]
    return "\n".join(out).replace("static const float PLACES[]", "static const float PLACES[][2]")


def main(source, out):
    t = Tables(json.loads(Path(source).read_text(encoding="utf-8")))
    body = tables(t)
    Path(out).mkdir(parents=True, exist_ok=True)
    (Path(out) / "sandy_home_names.h").write_text(header(t), encoding="utf-8")
    (Path(out) / "sandy_home_tables.inc").write_text(body, encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:3])
