"""copyfloors.py - Copy to like floors {C}: the mesh shown, finished or not, onto levels with the same layout.

The engine matches the two layouts and says where each node goes (app/mapping.py). It does not look at thickness or loads, so that is
checked here first: a part of the slab with one thickness and one load must lie on one such part there, or a copied element could lie over two.
Columns and walls deleted on the first level do not count for the layout. They stay on the other level unless the user ticks otherwise.
"""
from __future__ import annotations

import math
from dataclasses import replace

from shapely.geometry import Point, Polygon
from shapely.ops import unary_union

import drawn
import evenout
import rings
import service
from app import mapping
from app.slab import partners, prepare
from rings import params_of
from project import Refused, now

SLIVER = 1.0                  # in: parts that lie this close count as lying on the same line


def _polys(floor):
    pts = {q["uid"]: (float(q["x"]), float(q["y"])) for q in floor["points"]}
    out = []
    for s in floor["shells"]:
        xy = [pts[u] for u in (s.get("vertices") or []) if u in pts]
        if len(xy) > 2:
            out.append((s, Polygon(xy).buffer(0)))
    return out


def _parts(floor, left_out, left_uids):
    mat, by = evenout.materials(floor), {}
    for s, g in _polys(floor):
        if s.get("section") not in left_out and str(s["uid"]) not in left_uids:
            by.setdefault(mat[str(s["uid"])], []).append(g)
    return {k: unary_union(v) for k, v in by.items()}


def _name(text):
    thick, loads = eval(text, {"__builtins__": {}})          # written by evenout.materials: a repr of plain values
    return f"{thick:g} in" if isinstance(thick, (int, float)) else str(thick), tuple(loads)


def parts_differ(floor_a, floor_b, params):
    """'' when every part of A lies on one part of B, else the reason."""
    a, b = (_parts(f, set(params.get("exclude_sections") or []), {str(u) for u in params.get("exclude_slab_uids") or []}) for f in (floor_a, floor_b))
    for ka, ga in a.items():
        over = [kb for kb, gb in b.items() if not ga.intersection(gb).buffer(-SLIVER).is_empty]
        if len(over) > 1:
            names = sorted({_name(k)[0] for k in over})
            return f"another thickness there: {_name(ka)[0]} here, {' and '.join(names)} there" if len(names) > 1 else "another load there on part of the same slab"
    return ""


class Pair:
    """Level A as its mesh was made, level B dressed the same way."""

    def __init__(self, p, floor_a, floor_b_id):
        self.p, self.lv = p, drawn.level(p, floor_a)
        self.lv.settle()
        v = self.lv.view()
        if v["run_id"] is None:
            raise Refused("this level has no mesh to copy")
        _, self.run, fa, fb, self.params, self.columns, self.solid, self.openings, self.found, _ = service._map_pair(p, floor_b_id, v["run_id"])
        self.fid, self.out_a, self.p_a = int(floor_b_id), v["out"], params_of({**(self.run.get("params") or {}), "exclude_slab_uids": v["out"]["slab"]})
        self.full_b = fb
        self.floor_a = drawn.floor_out(fa, self.out_a)
        full = mapping._match({**fa, "plan_segments": [g for g in fa["plan_segments"] if g["kind"] == "WALL"]}, {**fb, "plan_segments": [g for g in fb["plan_segments"] if g["kind"] == "WALL"]}) if fa["shells"] and fb["shells"] else None
        gone = {"col": [], "wall": []}           # the same columns and walls there, by their place
        if full:
            for i, (j, _) in full["cols"].items():
                if str(full["cols_a"][i]["uid"]) in set(map(str, self.out_a["col"])):
                    gone["col"].append(str(full["cols_b"][j]["uid"]))
            for i, (j, _) in full["segs"].items():
                if str(full["segs_a"][i]["uid"]) in set(map(str, self.out_a["wall"])):
                    gone["wall"].append(str(full["segs_b"][j]["uid"]))
        self.gone = gone
        self.floor_b = drawn.floor_out(fb, gone)

    def match(self):
        """(the reason it cannot be copied or '', the engine's match, both levels as the engine meshes them)"""
        why = parts_differ(self.floor_a, self.floor_b, {**self.params, "exclude_slab_uids": []})
        if why:
            return why, None
        p_b = replace(self.p_a, exclude_slab_uids=partners(self.floor_a, self.floor_b, self.p_a.exclude_slab_uids))
        self.params["exclude_slab_uids"] = p_b.exclude_slab_uids
        a, b = prepare(self.floor_a, self.p_a)[0], prepare(self.floor_b, p_b)[0]
        if not a["shells"] or not b["shells"]:
            return "every slab object is left out there", None
        m = mapping._match(a, b)
        return "; ".join(m["differences"][:2]), m


def like(p, floor_id):
    """Every other level: can the mesh shown be copied to it, and if not, why."""
    out = []
    for fid in p.floor_ids():
        if fid == int(floor_id):
            continue
        q = Pair(p, floor_id, fid)
        why, _ = q.match()
        lv = drawn.level(p, fid).view()
        out.append({"floor_id": fid, "story_label": q.full_b["story_label"], "same": not why, "why": why, "drawn": bool(lv["drawn"]), "mesh": lv["run_id"] is not None,
                    "deleted_there": len(q.gone["col"]) + len(q.gone["wall"])})
    return out


def copy(p, floor_id, targets, also_delete=False):
    """A new version on every target, as one step there. -> [{"floor_id", "story_label", "run_id"}]"""
    done = []
    for fid in targets:
        q = Pair(p, floor_id, fid)
        why, m = q.match()
        if why:
            raise Refused(f"{q.full_b['story_label']}: {why}", 409)
        mover = mapping._Mover(m)
        src = q.lv
        with src.lock:
            mesh = src._mesh()
            if mesh is None:                     # a run nobody drew on
                r = q.run
                mesh = rings.make([(n["local_uid"], n["x"], n["y"]) for n in r["nodes"]],
                                  [{"id": e["local_uid"], "r": e["nodes"], "par": e.get("parent_uid"), "sec": e.get("section")} for e in r["elements"]], r.get("rim") or ())
            xy = {u: list(mover.move(tuple(c))) for u, c in mesh["xy"].items()}
            faces, rim = {k: dict(f) for k, f in mesh["faces"].items()}, [list(mover.move(tuple(c))) for c in mesh["rim"]]
        shells = [(s, g) for s, g in _polys(q.floor_b) if s.get("section") not in set(q.params.get("exclude_sections") or [])]
        for f in faces.values():
            r = [xy[u] for u in f["r"]]
            g = Polygon(r).buffer(0) if len(r) > 2 else None
            at = g.representative_point() if g is not None and not g.is_empty else Point(sum(c[0] for c in r) / len(r), sum(c[1] for c in r) / len(r))
            s = next((s for s, h in shells if h.contains(at)), None) or min(shells, key=lambda t: t[1].distance(at))[0]
            f.update(par=str(s["uid"]), sec=s["section"])
        params = {**(q.run.get("params") or {}), **{k: q.params[k] for k in ("exclude_column_uids", "exclude_sections", "exclude_slab_uids")}, "columns": q.columns,
                  "mapping": {"source_run_id": q.run["id"], "source_floor_id": int(floor_id), "source_story": q.floor_a["story_label"], "notes": m["notes"]}}
        params.pop("openings", None)
        if q.openings:
            params["openings"] = {**q.openings, "partly": [], "not_cut": []}
        target = drawn.level(p, fid)
        run = {k: q.run.get(k) for k in ("status", "engine_version", "rejection_reason", "auto_tuned", "line_edits")}
        run.update(params=params, copied_at=now(), source_run_id=q.run["id"])
        rid = target.put_copy(f"Copy from {q.floor_a['story_label']}", run, {"xy": xy, "faces": faces, "rim": rim}, q.gone if also_delete else None)
        done.append({"floor_id": fid, "story_label": q.full_b["story_label"], "run_id": rid})
    return done
