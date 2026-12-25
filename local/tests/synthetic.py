"""synthetic.py - a small made-up building for the tests. No project data.

Two levels (L02, L03) with the same layout: a 1440 x 1080 in slab, a column grid, one core wall, one recorder column,
one column labelled Dummy, a second slab type (DummySlab) and two openings. `python local/tests/synthetic.py out.txt`
writes the tables as the text that was used to build tests/data/demo.accdb.
"""
import sys

XS = [0, 360, 720, 1080, 1440]
YS = [0, 360, 720, 1080]
LEVELS = [("L02", 144.0), ("L03", 288.0)]


def tables():
    t = {k: [] for k in ("Story Definitions", "Point Object Connectivity", "Floor Object Connectivity", "Area Assignments - Section Properties",
                         "Area Assignments - Summary", "Area Load Assignments - Uniform", "Column Object Connectivity",
                         "Frame Assignments - Section Properties", "Wall Object Connectivity", "Slab Property Definitions")}
    n = 0
    for story, z in LEVELS:
        t["Story Definitions"].append({"Name": story})

        def point(x, y, pz=z, st=story):
            nonlocal n
            n += 1
            t["Point Object Connectivity"].append({"UniqueName": str(n), "Story": st, "PointBay": str(n), "X": float(x), "Y": float(y), "Z": float(pz)})
            return str(n)

        def slab(uid, label, pts, section):
            corners = [point(x, y) for x, y in pts]
            t["Floor Object Connectivity"].append({"Unique Name": uid, "Story": story, "FloorBay": label, "UniquePt1": corners[0], "UniquePt2": corners[1],
                                                   "UniquePt3": corners[2], "UniquePt4": corners[3], "Area": None, "Perimeter": None, "Order": 1})
            t["Area Assignments - Section Properties"].append({"Story": story, "UniqueName": uid, "Section Property": section, "Property Type": "Slab"})
            t["Area Assignments - Summary"].append({"UniqueName": uid, "Diaphragm": "D1"})
            t["Area Load Assignments - Uniform"].append({"UniqueName": uid, "Load Pattern": "SDL", "Direction": "Gravity", "Load": 0.0002})

        slab(f"F1{story}", "F1", [(0, 0), (1440, 0), (1440, 1080), (0, 1080)], "S10")
        slab(f"F2{story}", "F2", [(1440, 0), (1680, 0), (1680, 360), (1440, 360)], "DummySlab")
        cols = [(x, y, "C24", f"C{i}") for i, (x, y) in enumerate((x, y) for x in XS for y in YS)]
        cols += [(900, 540, "DriftRecorder", "R1"), (540, 900, "C24", "Dummy1")]
        for k, (x, y, sec, label) in enumerate(cols):
            below = point(x, y, z - 144, "BASE")
            top = point(x, y)
            uid = f"{story}-col{k}"
            t["Column Object Connectivity"].append({"Unique Name": uid, "Story": story, "ColumnBay": label, "UniquePtI": below, "UniquePtJ": top})
            t["Frame Assignments - Section Properties"].append({"UniqueName": uid, "Section Property": sec})
        a, b = point(360, 360), point(360, 720)
        c, d = point(360, 360, z - 144, "BASE"), point(360, 720, z - 144, "BASE")
        t["Wall Object Connectivity"].append({"UniqueName": f"{story}-w1", "Story": story, "WallBay": "W1", "UniquePt1": a, "UniquePt2": b, "UniquePt3": d, "UniquePt4": c})
    t["Slab Property Definitions"] = [{"Name": "S10", "Slab Thickness": 10.0, "Material": "C6000", "Modeling Type": "Membrane"},
                                      {"Name": "DummySlab", "Slab Thickness": 1.0, "Material": "C6000", "Modeling Type": "Membrane"}]
    return t


def etabs_text():
    lines = ['UNITS "KIP" "IN" "F"']
    for story, _ in reversed(LEVELS):
        lines.append(f'STORY "{story}" HEIGHT 144')
    for i, (x0, y0, x1, y1) in enumerate([(780, 420, 1020, 660), (1140, 840, 1200, 900)]):
        ids = []
        for k, (x, y) in enumerate([(x0, y0), (x1, y0), (x1, y1), (x0, y1)]):
            ids.append(f"o{i}{k}")
            lines.append(f'POINT "o{i}{k}" {x} {y}')
        lines.append(f'AREA "O{i + 1}" AREA 4 ' + " ".join(f'"{p}"' for p in ids) + " 0 0 0 0")
        for story, _ in LEVELS:
            lines.append(f'AREAASSIGN "O{i + 1}" "{story}" OPENING "Yes"')
    return "\n".join(lines) + "\n"


KINDS = {"X": "D", "Y": "D", "Z": "D", "Load": "D", "Area": "D", "Perimeter": "D", "Slab Thickness": "D", "Order": "L"}


def as_text():
    out = []
    for name, rows in tables().items():
        cols = list(dict.fromkeys(k for r in rows for k in r))
        out.append("#T\t" + name + "\t" + "\t".join(f"{c}:{KINDS.get(c, 'T')}" for c in cols))
        out += ["\t".join("\\N" if r.get(c) is None else str(r[c]) for c in cols) for r in rows]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        f.write(as_text())
