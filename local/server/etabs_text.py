"""etabs_text.py - the slab openings of an ETABS text model (.$et / .e2k). Port of backend/src/parser/etabsText.js.

Pure: text in, data out: {"stories": {name: {"openings": [{uid, vertices}], "unread": [{uid, reason}], "wall": [uid]}},
"fileErrors": [..]}. Nothing is dropped silently.
"""
from __future__ import annotations

import math
import re

UNITS = re.compile(r'^UNITS\s+"([^"]*)"\s+"([^"]*)"')
STORY = re.compile(r'^STORY\s+"([^"]+)"')
POINT = re.compile(r'^POINT\s+"([^"]+)"\s+(\S+)\s+(\S+)')
AREA = re.compile(r'^AREA\s+"([^"]+)"\s+(\w+)\s+([0-9]+)\s+(.*)$')
ASSIGN = re.compile(r'^AREAASSIGN\s+"([^"]+)"\s+"([^"]+)"(.*)$')
IS_OPENING = re.compile(r'\bOPENING\s+"Yes"', re.I)


def _area(v) -> float:
    a = 0.0
    for i in range(len(v)):
        p, q = v[i], v[(i + 1) % len(v)]
        a += p[0] * q[1] - q[0] * p[1]
    return abs(a) / 2


def _number(s):
    try:
        v = float(s)
    except ValueError:
        return math.nan
    return int(v) if math.isfinite(v) and v.is_integer() else v


def _outline(a, points) -> dict:
    if a is None:
        return {"reason": "the file has no AREA line for it"}
    if len(a["ids"]) != a["n"]:
        return {"reason": f"its AREA line lists {len(a['ids'])} of {a['n']} points"}
    vertices = []
    for i in a["ids"]:
        p = points.get(i)
        if p is None or not all(math.isfinite(c) for c in p):
            return {"reason": f"point {i} is not in the file"}
        if not vertices or vertices[-1][0] != p[0] or vertices[-1][1] != p[1]:
            vertices.append(p)
    if len(vertices) > 1 and vertices[0][0] == vertices[-1][0] and vertices[0][1] == vertices[-1][1]:
        vertices.pop()
    if len(vertices) < 3 or not _area(vertices) > 0:
        return {"reason": "its points enclose no area in plan"}
    return {"vertices": vertices}


def parse_etabs_text(source: str) -> dict:
    points, areas, assigns, story_names, unit = {}, {}, {}, [], None
    for raw in str(source).split("\n"):
        line = raw.strip()
        if m := POINT.match(line):
            points[m[1]] = [_number(m[2]), _number(m[3])]
        elif m := ASSIGN.match(line):
            of = assigns.setdefault(m[2], {})
            of[m[1]] = of.get(m[1], "") + " " + m[3]
        elif m := AREA.match(line):
            n = int(m[3])
            areas[m[1]] = {"type": m[2], "n": n, "ids": [q for q in re.findall(r'"([^"]*)"', m[4])][:n]}
        elif m := STORY.match(line):
            story_names.append(m[1])
        elif unit is None and (m := UNITS.match(line)):
            unit = m[2].upper()

    if not story_names or not points:
        return {"stories": {}, "fileErrors": ["this is not an ETABS text model (.$et or .e2k): no stories or points were found"]}
    if unit != "IN":
        return {"stories": {}, "fileErrors": [
            "the file has no UNITS line, so its length unit is unknown" if unit is None
            else f"the file is in {unit} length units; this app works in inches. In ETABS set the units to inches and save the model again"]}

    stories = {s: {"openings": [], "unread": [], "wall": []} for s in dict.fromkeys([*story_names, *assigns])}
    for story, of in assigns.items():
        for uid, words in of.items():
            if not IS_OPENING.search(words):
                continue
            a = areas.get(uid)
            if a and a["type"] == "PANEL":
                stories[story]["wall"].append(uid)
                continue
            o = _outline(a, points)
            if "vertices" in o:
                stories[story]["openings"].append({"uid": uid, "vertices": o["vertices"]})
            else:
                stories[story]["unread"].append({"uid": uid, "reason": o["reason"]})
    return {"stories": stories, "fileErrors": []}
