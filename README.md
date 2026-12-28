# Floor Mesh Tool

Turns the coarse slab outlines of an ETABS model into a **conforming quad mesh** that is
ready for Perform3D: every column on a mesh node, every wall and beam along mesh edges,
every element inheriting its parent slab's section and loads. Then exports it back as
ETABS tables.

Built as a Springboard Software Engineering capstone, on a real high-rise model
(project 218243). On that building's podium and tower floors it replaces a meshing job
that is otherwise done by hand.

**Live app:** https://fmt-app.onrender.com (free hosting: the first load takes about a minute, and the first mesh run may need a retry while the mesh service wakes).
**Local tool:** it moved to a repository of its own on 2026-12-27; the last version here is commit e7bda59.

![meshed floor](docs/floor_p03_meshed.png)

## What it does

1. **Upload** the model's Access export (`File → Export → ETABS tables to Access`).
   The parser reads every story in about 1.5 s.
2. **Review** the parsed floor: slabs, walls, beams, columns, and a named reason for
   every object it left out (a ramp, a skewed wall, a column of another tower).
3. **Mesh** it, by hand-set density or by an automatic search over 15 settings.
4. **Check** the result against five hard rules, measured on the output:
   columns on nodes · walls/beams on edges · no folded element · area within 3 % ·
   no corner sharper than 12°.
5. **Edit** by adding or removing a full-span grid line, **re-run**, and **compare** runs.
6. **Export** an `.xlsx` of ETABS tables (points, floor objects, section and load
   assignments) — existing joints keep their ETABS names.
   It can also export a `csi-model/1` JSON of the floor for a CSI bridge to write into a copy of the model,
   and lists why when a run is not fit for that. Not tested in ETABS.
7. Optional: ask an AI model to **explain** a run's warnings in plain English.

## Architecture

```
React + react-konva  ──/api──►  Node + Express  ──►  PostgreSQL
  (frontend/)                    (backend/)
                                     │
                                     └──HTTP──►  Python + FastAPI mesh engine
                                                  (mesh-service/, stateless)
```

| Part | Job | Tested by |
|---|---|---|
| `backend/src/parser` | Access file → one floor JSON per story (plan reduction, named rejections) | Jest |
| `backend/src` | auth (bcrypt + JWT in an httpOnly cookie), projects, uploads, runs, export, AI seam | Jest + Supertest on a real Postgres |
| `mesh-service/app/engine.py` | the deterministic mesher | pytest, incl. the real building |
| `mesh-service/app/tune.py` | the density search | pytest |
| `frontend/src` | pages, plan canvas, mesh overlay, line edits | Vitest |

## The engine, in one paragraph

Collect every X and Y the mesh is forced to have a line at (columns, wall lines, straight
slab edges). Choose the fewest grid lines that put one within a tolerance of each —
**greedy interval stabbing**, provably minimal, checked against brute force in the
tests. Fill any gap wider than the target size. Then, instead of adding a line for every
feature, **bend** the nearest free grid node onto it, refusing any move that would fold
an element. Touching walls and coupling beams are merged into one **chain**: its line must
lie on mesh edges, but not every piece's end has to be a node — that is how the hand-made
Perform3D floors of this building are built. The grid's topology never changes, so the
mesh is conforming by construction. Same input, same output, every time.

The "AI" part is a **search**, not machine learning: `tune.py` tries 15 density settings,
discards every mesh that breaks a hard rule, and keeps the one with the fewest elements.
A separate, optional language-model call only *explains* a finished run; it never touches
geometry.

### Measured against the hand-made mesh

Same building, same floors (P03 to L06 (T3)), the engine given the column set the
engineer kept in the Perform3D model:

| | Engine | Hand-made |
|---|---|---|
| Elements, 10 floors | 2,502 | 1,759 |
| Columns on a node | all | all |
| Floors passing all five rules | 8 of 10 | — |

About 40 % more elements than a person makes, with every structural rule met. Given every
column of the gravity model instead (it has roughly 50 % more), the count rises to about
3,300.

## Run it on Windows

Needs Node.js 20+, Python 3.10+, PostgreSQL 14+.

1. `setup_first_time.bat` — once. Asks for your PostgreSQL password, installs everything,
   creates the database.
2. `start_all.bat` — every time. Opens the tool at http://localhost:3001.
3. `run_all_tests.bat` — all three suites.

`run_frontend.bat` is only for changing React code (live reload on port 5173).

## Deploy

`render.yaml` is a Render Blueprint: PostgreSQL, the mesh service, and the Express app,
which also serves the built pages (same origin, so the login cookie needs no
cross-site settings). Set `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` in the dashboard to
switch on the explanation feature.

## API

| Method | Path | |
|---|---|---|
| POST | `/api/auth/register` · `/login` · `/logout` | sets / clears the cookie |
| GET | `/api/auth/me` | who is logged in |
| GET POST | `/api/projects` | |
| GET PATCH DELETE | `/api/projects/:projectId` | |
| POST | `/api/projects/:projectId/uploads` | multipart `file` = the `.accdb` |
| GET DELETE | `/api/floors/:floorId` | |
| GET POST | `/api/floors/:floorId/mesh-runs` | history (newest first, `?page=`) / new run |
| GET DELETE | `/api/mesh-runs/:runId` | |
| GET | `/api/mesh-runs/compare?a=&b=` | |
| GET | `/api/mesh-runs/:runId/export.xlsx` | ETABS tables |
| POST | `/api/mesh-runs/:runId/explain` | AI summary, or `provider: "none"` |

Someone else's project, floor or run answers **404, not 403**, so the API does not reveal
that it exists.

## Springboard capstone steps

Steps 1–5 (ideas, proposal, screen flow, database model, API plan) and the Step 6
checklist are in [docs/springboard](docs/springboard/README.md).

## Out of scope (deliberately)

Skewed walls and beams (rejected with the measured skew), openings (their outlines are not
in this export), curved or sloped slabs other than by boundary-following, drag/split/merge
editing, multi-story batch runs, a live ETABS API round trip, and relaxing the full-span
grid itself — that is the real optimisation problem, and it comes after deployment.

## Data

`fixtures/gravity` and `fixtures/target` are parsed from a real project model. The raw
ETABS files are git-ignored. Confirm the firm allows the parsed geometry in a **public**
repository before pushing it to one.
