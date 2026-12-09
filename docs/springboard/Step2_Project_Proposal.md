# Capstone Proposal: Floor Mesh Tool

## 1. Problem

ETABS models are used for code-based seismic/wind design. For performance-based seismic assessment, the ETABS model is converted to a Perform3D (P3D) nonlinear model. ETABS meshes floor diaphragms internally during analysis — automatically, no user input. P3D has no equivalent meshing feature. Floors must be meshed manually before export.

Manual meshing on a 50-storey tower (with shared multi-tower podium/parking levels) takes up to 2 weeks. Mesh quality directly drives P3D runtime (2-3 weeks per run on dedicated hardware) — over-meshing makes already-long runs longer.

This is the one step in the ETABS→P3D pipeline I haven't automated, despite building the rest of the transfer process (ETABS/P3D API tools, already in use).

## 2. Users

Structural engineers doing performance-based seismic design — ETABS→P3D workflow. Real use case at Glotman Simpson (Vancouver).

## 3. User Flow

1. Upload ETABS export tables for one story (section 4).
2. Tool renders floor outline, columns, walls, openings for visual confirmation.
3. User clicks "Mesh" → engine generates minimum-element quad mesh per rules in section 5.
4. User reviews/edits result: drag lines, split/merge elements, add points (auto-splits intersected elements).
5. Export meshed tables (same format as input, more elements).

Pushing meshed data into a live ETABS/P3D model is out of scope — handled by existing API tools.

## 4. Input Data

Per-story ETABS export tables:

| Table | Content |
|---|---|
| Point Object Connectivity | X, Y, Z per node |
| Floor Object Connectivity | Shell elements, 4 corner points each |
| Column Object Connectivity | Column locations |
| Wall Object Connectivity | Walls as 2 endpoints |
| Shell Assignments - Sections | Slab thickness per element |
| Shell Loads - Uniform | Load per element |
| Slab Property Definitions | Thickness/material lookup |

Input = unmeshed (few elements). Output = same tables, same geometry, more elements. Sample file in project folder.

## 5. Meshing Rules

1. All elements are 4-sided.
2. Minimize element count.
3. Columns sit on mesh nodes — typically shared by 4 elements, depending on location.
4. Division lines run full-span, edge to edge.
5. Wall corners/ends are mandatory division points.
6. Openings excluded from mesh; their edges are division lines.
7. Total floor area unchanged.

## 6. Meshing Approach (AI component)

Rule 2 (min elements) has no closed-form solution — search required. Approach: search/optimization algorithm (simulated annealing or genetic algorithm).

1. Generate a valid starting mesh (rules satisfied, not yet minimal).
2. Try local moves (shift line, merge elements).
3. Accept moves that reduce element count without breaking rules.
4. Iterate until no improvement.

No training data required — rules are checked directly per floor plan, every decision traceable. A trained ML model was considered and rejected: no labeled mesh dataset exists, and building one means meshing floors manually first — defeats the purpose.

## 7. Output

Same table set as input, more elements, thickness/load carried through to each new element from its parent region.

## 8. Tech Stack (proposed, to confirm with mentor)

- Frontend: React + Konva (canvas-based editor — drag, split, merge, add point).
- Backend: Node/Express (Springboard track).
- Meshing engine: separate Python service for the optimization algorithm only — isolates Python learning to one component instead of the whole stack.
- DB: PostgreSQL — geometry data is relational (element→4 points, element→load, element→section).
- Deploy: Render (frontend, Node backend, Python service, Postgres).

## 9. Database (high level)

Users → Projects → Floors (one per uploaded story) → Mesh runs (versioned results) → geometry tables (points, elements, columns, walls, openings, loads, thicknesses) linked to mesh run.

## 10. Scope

**MVP**: one story, rectangular outline, columns only, no walls/openings. Upload → auto-mesh → view → export.

**Next**: walls (forced division points), openings, irregular outlines, full interactive editing.

**Out of scope**: live ETABS/P3D round-trip (existing tools handle this), multi-story batch processing.

**Error handling**: case-by-case as encountered, no upfront validation framework.

## 11. Why This Matters

Last unautomated step in my ETABS→P3D pipeline. Manual meshing currently up to 2 weeks/project. Direct time savings on every high-rise performance-based seismic project at the firm.
