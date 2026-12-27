"""check_export.py - the check before an export: every error and every place that breaks a mesh rule. It never blocks anything.

    check(p, run_id) -> [{"kind", "text", "at": [x, y] in model inches or None, "red": bool}]

In this order, one line per place: folded elements and elements with no area; the unfinished places of the page (rings.unfinished);
the broken rules of the run's metrics; what the JS model export refuses a run for (etabs_model.problems).
"""
from __future__ import annotations

import drawn
import etabs_model
import rings
import service
from project import Refused

PLACED = {"slab not meshed": "gaps", "mesh beyond the slab edge": "overhangs"}       # rule lines whose pieces have a place


def newer_upload(p, floor_id):
    """The file of a later upload of this level, or None."""
    mine = p.floor(floor_id)
    for fid in reversed([i for i in p.floor_ids() if i > int(floor_id)]):
        f = p.floor(fid)
        if f["story_label"] == mine["story_label"] and f.get("source_sha256") != mine.get("source_sha256"):
            return f.get("source_filename")
    return None


def checked(p, run_id):
    """-> (floor, run): the level as this mesh is meant to cover it, without what was deleted."""
    fid = p.floor_of_run(run_id)
    lv = drawn.level(p, fid)
    with lv.lock:
        lv.settle()                              # what was drawn last is in the run file
        run = p.run(run_id, fid)
        if run["status"] != "SUCCEEDED":
            raise Refused("only a succeeded run can be checked and exported")
        if lv.drawn and run["id"] == lv.run_id(lv.ver) and lv._mesh() is not None:
            return lv.measured_floor(run), run
        return drawn.floor_out(service.floor_of_run(p, fid, run), lv.out), run


def _mean(r):
    return [sum(q[0] for q in r) / len(r), sum(q[1] for q in r) / len(r)] if r else None


def check(p, run_id) -> list:
    floor, run = checked(p, run_id)
    out, done = [], set()

    def add(kind, message, at=None, red=False, key=None):
        if key is None:
            key = (message, None if at is None else tuple(at))
        if key not in done:
            done.add(key)
            out.append({"kind": kind, "text": message, "at": None if at is None else [at[0], at[1]], "red": red})

    def source(what, make):
        try:
            make()
        except Exception as e:                   # a mesh too broken for one source still gets the lines of the others
            add("check", f"the {what} could not be checked: {type(e).__name__}: {e}")

    def shapes():
        mesh = rings.of_run(run)
        for k, f in mesh["faces"].items():
            r = [mesh["xy"][u] for u in f["r"]]
            flat = len(set(f["r"])) < 3 or abs(rings.area(r)) < etabs_model.MIN_AREA
            if flat or rings.folded(r):
                name = f"FM{run['id']}-F{k}"
                add("no area" if flat else "folded", f"element {name} has no area: not written to the files" if flat else f"folded element {name}",
                    _mean(r), True, ("f", k))

    def places():
        mesh = rings.of_run(run)
        params = run.get("params") or {}
        uids, sections = {str(u) for u in params.get("exclude_column_uids") or []}, params.get("exclude_column_sections")
        sections = ["DriftRecorder"] if sections is None else sections
        cols = [c for c in floor.get("plan_columns", []) if str(c["uid"]) not in uids and c.get("section") not in sections]
        for u in rings.unfinished(mesh, floor, cols):
            key, what = u["key"], u["what"]
            kind = "column" if key[0] == "c" else "node" if "at one node" in what else "folded" if u["red"] else "corners"
            add(kind, what, u["p"], u["red"], ("c", key[1:]) if key[0] == "c" else (key[0], int(key[1:])))

    def rules():
        m = run.get("metrics")
        if not m:
            return
        broken = m.get("broken_rules")
        if broken is None:                       # a drawn mesh is measured without them
            params = rings.params_of(run.get("params"))
            from app.tune import broken_rules
            broken = broken_rules(m, params)
        part = any(len(e["nodes"]) != 4 for e in run["elements"])
        for line in broken:
            here = pieces(line)
            for q in here:
                add("rule", f"{line.split(':')[0]}: {q['area'] / 144:.1f} sq ft, {q['width']:.0f} in wide", (q["x"], q["y"]))
            if not here:
                all_ = line.startswith(("area off", *PLACED))          # measured over all elements (rings.coverage)
                add("rule", line + (" (measured on the finished elements only)" if part and not all_ else ""))

    def pieces(line):
        """The places of a line about slab without mesh or mesh beyond the slab: the pieces over 100 sq in."""
        if not line.startswith(tuple(PLACED)):
            return []
        from app.slab import prepare
        p_ = rings.params_of(run.get("params"))
        uids = {str(u) for u in p_.exclude_column_uids}
        cols = [c for c in floor.get("plan_columns", []) if str(c["uid"]) not in uids and c.get("section") not in p_.exclude_column_sections]
        found = rings.coverage(rings.of_run(run), prepare(floor, p_)[0], p_, cols)
        return [q for q in found[next(v for k, v in PLACED.items() if line.startswith(k))] if q["area"] > 100]

    def model():
        for message, at, key in etabs_model.problems(floor, run, newer_upload(p, p.floor_of_run(run_id))):
            add("etabs", message, at, False, key)

    source("shapes of the elements", shapes)
    source("unfinished places", places)
    source("mesh rules", rules)
    source("ETABS model file", model)
    return out
