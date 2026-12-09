# Floor Mesh Tool — Database Model

**Capstone Step 4 · Plan Database Model**

- **Project:** Floor Mesh Tool (ETABS → Perform3D)
- **Author:** Qusay Al Chatti
- **Database:** PostgreSQL 16 (Render managed)
- **Status:** Canonical source of truth for the data model. `Capstone_Roadmap.md` §6 is kept in sync from this file — edit here, propagate there.
- **Supersedes:** the schema sketch in Roadmap v2 §6 (see §7 for every change and why).
- **Verified:** schema executed against PostgreSQL 16.13; 14 tables, 18 indexes, 13 constraint-behaviour tests (§11).

---

## 0. Reading guide

| Section | Answers |
|---|---|
| §1 | What is the shape of the data, at a glance (ERD) |
| §2 | Design rules that apply to every table |
| §3 | Table-by-table specification with DDL |
| §4 | Relationships, cascade behaviour, ownership/authorization |
| §5 | Indexes and expected row counts |
| §6 | How the schema serves each export block |
| §7 | What changed from Roadmap §6, and why |
| §8 | Challenges and shortcomings (Step 4 explicitly asks for this) |
| §9 | Open questions for the mentor |

---

## 1. Entity-relationship diagram

```mermaid
erDiagram
    users ||--o{ projects : owns
    projects ||--o{ floors : contains
    floors ||--o{ points : "parsed nodes"
    floors ||--o{ shells : "coarse quads"
    floors ||--o{ slab_props : "section lookup"
    floors ||--o{ plan_columns : "forced points"
    floors ||--o{ plan_segments : "forced lines (WALL|BEAM)"
    floors ||--o{ p3d_groups : "pass-through"
    floors ||--o{ mesh_runs : "versioned runs"

    points ||--o{ shells : "p1..p4 corners"
    shells ||--o{ shell_loads : "uniform loads"

    mesh_runs ||--o{ mesh_run_line_edits : "manual line ADD/REMOVE"
    mesh_runs ||--o{ mesh_points : "refined nodes"
    mesh_runs ||--o{ mesh_shells : "refined quads"
    mesh_runs ||--o| mesh_runs : "parent_run_id (lineage)"
    mesh_points ||--o{ mesh_shells : "p1..p4 corners"
    shells ||--o{ mesh_shells : "parent (property inheritance)"

    users {
        bigint id PK
        citext email UK
        text password_hash
        timestamptz created_at
    }
    projects {
        bigint id PK
        bigint user_id FK
        text name
        text description
        timestamptz created_at
    }
    floors {
        bigint id PK
        bigint project_id FK
        text story_label
        float8 story_elev_z
        text source_filename
        text source_sha256
        text parse_engine_version
        float8 bbox_x_min
        float8 bbox_x_max
        float8 bbox_y_min
        float8 bbox_y_max
        timestamptz uploaded_at
    }
    points {
        bigint id PK
        bigint floor_id FK
        text etabs_uid
        text label
        float8 x
        float8 y
        float8 z
    }
    shells {
        bigint id PK
        bigint floor_id FK
        text etabs_uid
        text label
        bigint p1_id FK
        bigint p2_id FK
        bigint p3_id FK
        bigint p4_id FK
        text section_name
        float8 area
        float8 perimeter
    }
    shell_loads {
        bigint id PK
        bigint shell_id FK
        text load_pattern
        text direction
        float8 load_ksi
    }
    slab_props {
        bigint id PK
        bigint floor_id FK
        text section_name
        float8 thickness_in
        text material
    }
    plan_columns {
        bigint id PK
        bigint floor_id FK
        text etabs_uid
        text label
        float8 x
        float8 y
    }
    plan_segments {
        bigint id PK
        bigint floor_id FK
        text kind
        text etabs_uid
        text label
        float8 x1
        float8 y1
        float8 x2
        float8 y2
    }
    p3d_groups {
        bigint id PK
        bigint floor_id FK
        text label
        int group_index
    }
    mesh_runs {
        bigint id PK
        bigint floor_id FK
        bigint parent_run_id FK
        float8 tolerance_t
        text status
        text rejection_reason
        int element_count
        float8 area_error
        jsonb validation_warnings
        text engine_version
        timestamptz created_at
    }
    mesh_run_line_edits {
        bigint id PK
        bigint mesh_run_id FK
        char axis
        float8 coordinate
        text edit_type
    }
    mesh_points {
        bigint id PK
        bigint mesh_run_id FK
        int local_uid
        float8 x
        float8 y
        boolean is_original
    }
    mesh_shells {
        bigint id PK
        bigint mesh_run_id FK
        int local_uid
        int p1
        int p2
        int p3
        int p4
        float8 area
        text section_name
        float8 thickness_in
        bigint parent_shell_id FK
    }
```

**Three layers, read top to bottom:**

1. **Account layer** — `users` → `projects` → `floors`. Generic CRUD. This is what Springboard grades.
2. **As-parsed layer** — everything hanging off `floors`. Immutable after upload: the tool never edits parsed geometry, it only reads it. If the input is wrong, you re-upload.
3. **Run layer** — `mesh_runs` and its children. Append-only, versioned, many per floor.

The boundary between layer 2 and layer 3 is the important one: **a mesh run never writes into layer 2.** That is what makes "re-run at a different tolerance and compare" safe.

---

## 2. Rules that apply everywhere

```sql
-- Every table follows these, so they are stated once instead of repeated 15 times.

-- 1. Surrogate PK. BIGINT, never a natural key.
--    Why: ETABS unique names are only unique within one export file, not globally.
id            BIGSERIAL PRIMARY KEY,

-- 2. Coordinates are DOUBLE PRECISION (float8), never NUMERIC.
--    Why: they are inches, large and signed (e.g. -18432.75). NUMERIC would imply
--    exact decimal semantics the geometry does not have. See §8.3 — the DB stores
--    them, it never compares them for equality.
x             DOUBLE PRECISION NOT NULL,

-- 3. Timestamps are TIMESTAMPTZ, defaulted in the DB, never set by the app.
created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),

-- 4. Every FK is indexed and has an explicit ON DELETE rule (§4.2).
--    Postgres does NOT auto-index foreign keys. Forgetting this makes
--    cascade deletes do a sequential scan per child table.

-- 5. Enumerated values are TEXT + CHECK, not a Postgres ENUM type.
--    Why: adding a value to a real ENUM requires ALTER TYPE and is awkward in
--    migrations. A CHECK constraint is a one-line migration.
status        TEXT NOT NULL CHECK (status IN ('PENDING','RUNNING','SUCCEEDED','REJECTED','FAILED')),
```

**Units:** all lengths in inches, matching the ETABS export. Loads in ksi. There is no unit column — the pipeline is single-unit by contract, and a unit column would create a conversion path nobody tests. If that ever changes it is a migration, not a nullable column added defensively today.

---

## 3. Table specifications

### 3.1 Account layer

```sql
CREATE TABLE users (
  id             BIGSERIAL PRIMARY KEY,
  email          CITEXT      NOT NULL UNIQUE,   -- CITEXT: case-insensitive.
                                                -- Qusay@x.com and qusay@x.com are ONE account.
                                                -- Doing this with LOWER() in app code is the
                                                -- classic duplicate-account bug.
  password_hash  TEXT        NOT NULL,          -- bcrypt output. Never the password.
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE projects (
  id           BIGSERIAL PRIMARY KEY,
  user_id      BIGINT      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name         TEXT        NOT NULL,
  description  TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),

  -- Two users may both have a project called "Bellevue"; ONE user may not have two.
  CONSTRAINT projects_unique_name_per_user UNIQUE (user_id, name)
);

CREATE TABLE floors (
  id                   BIGSERIAL PRIMARY KEY,
  project_id           BIGINT      NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  story_label          TEXT        NOT NULL,   -- e.g. "L12 (T2)" — the tower-suffix convention
  story_elev_z         DOUBLE PRECISION NOT NULL, -- Z is carried, never compared (Roadmap §2)
  source_filename      TEXT        NOT NULL,
  source_sha256        TEXT        NOT NULL,   -- checksum of the uploaded workbook.
                                               -- Powers the Phase 4 round-trip test ("export ->
                                               -- re-upload -> identical") and lets the UI warn
                                               -- "you already uploaded this file".
  parse_engine_version TEXT        NOT NULL,   -- which parser build produced this row set.
                                               -- Without it, a parser bug fixed in week 6 leaves
                                               -- you unable to tell which floors are suspect.
  bbox_x_min           DOUBLE PRECISION NOT NULL,  -- floor boundary box, cached (see §7.6)
  bbox_x_max           DOUBLE PRECISION NOT NULL,
  bbox_y_min           DOUBLE PRECISION NOT NULL,
  bbox_y_max           DOUBLE PRECISION NOT NULL,
  uploaded_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
```

**No UNIQUE on `(project_id, story_label)`.** Re-uploading the same story after fixing the ETABS model is a normal workflow, and both copies should be able to coexist until the user deletes one. Uniqueness here would force a destructive overwrite.

---

### 3.2 As-parsed layer — floor geometry

```sql
CREATE TABLE points (
  id         BIGSERIAL PRIMARY KEY,
  floor_id   BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  etabs_uid  TEXT   NOT NULL,               -- "Unique Name" from the export
  label      TEXT,
  x          DOUBLE PRECISION NOT NULL,
  y          DOUBLE PRECISION NOT NULL,
  z          DOUBLE PRECISION NOT NULL,     -- retained for export fidelity only

  -- ETABS UIDs are unique WITHIN one export, so the uniqueness is scoped to the floor.
  -- This is also the lookup key the parser uses to resolve shell corners.
  CONSTRAINT points_uid_per_floor UNIQUE (floor_id, etabs_uid)
);

CREATE TABLE shells (
  id            BIGSERIAL PRIMARY KEY,
  floor_id      BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  etabs_uid     TEXT   NOT NULL,
  label         TEXT,

  -- Corners as real FKs, not copied UID strings.
  -- IN:  four point rows that must already exist on the same floor.
  -- OUT: the DB now refuses to store a shell whose corner does not exist —
  --      a whole class of parser bug becomes impossible instead of merely unlikely.
  p1_id         BIGINT NOT NULL REFERENCES points(id) ON DELETE RESTRICT,
  p2_id         BIGINT NOT NULL REFERENCES points(id) ON DELETE RESTRICT,
  p3_id         BIGINT NOT NULL REFERENCES points(id) ON DELETE RESTRICT,
  p4_id         BIGINT NOT NULL REFERENCES points(id) ON DELETE RESTRICT,

  section_name  TEXT   NOT NULL,            -- from "Shell Assignments - Sections".
                                            -- Collapsed from the roadmap's separate
                                            -- shell_sections table (§7.2).
  area          DOUBLE PRECISION,
  perimeter     DOUBLE PRECISION,

  CONSTRAINT shells_uid_per_floor UNIQUE (floor_id, etabs_uid)
);

CREATE TABLE shell_loads (
  id            BIGSERIAL PRIMARY KEY,
  shell_id      BIGINT NOT NULL REFERENCES shells(id) ON DELETE CASCADE,
  load_pattern  TEXT   NOT NULL,            -- e.g. "SDL", "LL"
  direction     TEXT   NOT NULL,            -- e.g. "Gravity"
  load_ksi      DOUBLE PRECISION NOT NULL,

  -- One value per (shell, pattern, direction). A duplicate is a parse error,
  -- not a second load to be silently summed.
  CONSTRAINT shell_loads_unique UNIQUE (shell_id, load_pattern, direction)
);

CREATE TABLE slab_props (
  id            BIGSERIAL PRIMARY KEY,
  floor_id      BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  section_name  TEXT   NOT NULL,
  thickness_in  DOUBLE PRECISION NOT NULL,
  material      TEXT   NOT NULL,

  -- THIS is the property-inheritance lookup key (Roadmap §4.1 Step 4):
  --   mesh cell -> parent shell -> section_name -> (thickness_in, material)
  -- Uniqueness here is what makes that lookup single-valued rather than "pick one".
  CONSTRAINT slab_props_section_per_floor UNIQUE (floor_id, section_name)
);
```

---

### 3.3 As-parsed layer — forced geometry (the mesh constraints)

```sql
-- A column reduces to ONE plan point (I and J collapse). Roadmap §2.
CREATE TABLE plan_columns (
  id         BIGSERIAL PRIMARY KEY,
  floor_id   BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  etabs_uid  TEXT   NOT NULL,
  label      TEXT,
  x          DOUBLE PRECISION NOT NULL,
  y          DOUBLE PRECISION NOT NULL,
  CONSTRAINT plan_columns_uid_per_floor UNIQUE (floor_id, etabs_uid)
);

-- Walls AND beams both reduce to TWO distinct plan points -> a segment.
-- One table with a kind discriminator, not two identical tables (§7.3).
CREATE TABLE plan_segments (
  id         BIGSERIAL PRIMARY KEY,
  floor_id   BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  kind       TEXT   NOT NULL CHECK (kind IN ('WALL','BEAM')),
  etabs_uid  TEXT   NOT NULL,
  label      TEXT,
  x1         DOUBLE PRECISION NOT NULL,
  y1         DOUBLE PRECISION NOT NULL,
  x2         DOUBLE PRECISION NOT NULL,
  y2         DOUBLE PRECISION NOT NULL,

  -- WORKING CASE: a wall from (100,0) to (100,480) -> stored, x1<>x2 or y1<>y2. OK.
  -- FAILURE CASE: a "wall" whose two plan points collapsed to (100,0)-(100,0).
  --               That means the source was a sloped/raked wall, or malformed data.
  --               Roadmap §2 says reject with a named reason — this CHECK is the
  --               last line of defence if the parser assertion is ever bypassed.
  CONSTRAINT plan_segments_non_degenerate CHECK (x1 <> x2 OR y1 <> y2),

  -- MVP is axis-aligned only (Roadmap §3.3). Skew is rejected in the parser with a
  -- named reason; this constraint makes the assumption explicit and enforced.
  -- Phase 7 (skewed geometry) drops this constraint deliberately, as a migration.
  CONSTRAINT plan_segments_axis_aligned CHECK (x1 = x2 OR y1 = y2),

  -- uid is unique per kind: a wall and a beam may share a UID across blocks.
  CONSTRAINT plan_segments_uid_per_floor UNIQUE (floor_id, kind, etabs_uid)
);

-- Pass-through block. Read on ingest, rewritten verbatim on export.
-- Missing from Roadmap §6 entirely (§7.5) — without it, export cannot reproduce
-- the `P3D Group` block and the downstream workbook loses its grouping.
CREATE TABLE p3d_groups (
  id           BIGSERIAL PRIMARY KEY,
  floor_id     BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  label        TEXT   NOT NULL,
  group_index  INTEGER NOT NULL,            -- "index" is a reserved word in some dialects;
                                            -- named group_index to stay portable
  CONSTRAINT p3d_groups_label_per_floor UNIQUE (floor_id, label)
);
```

Note the CHECK constraints on `plan_segments`. They restate rules the parser already enforces. That is deliberate: the parser is the place that produces a *good error message*, the constraint is the place that guarantees a bad row never lands. Two layers, two jobs.

---

### 3.4 Run layer

```sql
CREATE TABLE mesh_runs (
  id                  BIGSERIAL PRIMARY KEY,
  floor_id            BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,

  -- Lineage. A run created by "add a division line and re-run" points at the run it
  -- was derived from. NULL = a fresh run straight from the parsed floor.
  -- ON DELETE SET NULL: deleting a parent run must not cascade away its children.
  parent_run_id       BIGINT REFERENCES mesh_runs(id) ON DELETE SET NULL,

  tolerance_t         DOUBLE PRECISION NOT NULL CHECK (tolerance_t >= 0),
  status              TEXT NOT NULL
                        CHECK (status IN ('PENDING','RUNNING','SUCCEEDED','REJECTED','FAILED')),

  -- R3: the engine rejects out-of-scope geometry with a NAMED reason.
  -- Roadmap §6 had nowhere to store that reason (§7.4).
  rejection_reason    TEXT,

  element_count       INTEGER,
  area_error          DOUBLE PRECISION,

  -- Aspect-ratio outliers etc. — "warn, do not block" (Roadmap §4.2).
  -- JSONB because the warning set will grow and each kind carries different fields;
  -- a table per warning type is over-modelling for something only ever displayed.
  validation_warnings JSONB NOT NULL DEFAULT '[]'::jsonb,

  engine_version      TEXT NOT NULL,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),

  -- A rejected run without a reason is exactly the failure mode R3 exists to prevent.
  -- The DB refuses to store one.
  CONSTRAINT mesh_runs_rejection_has_reason
    CHECK (status <> 'REJECTED' OR rejection_reason IS NOT NULL),

  -- A succeeded run must carry its metrics, or Compare Runs renders blanks.
  CONSTRAINT mesh_runs_success_has_metrics
    CHECK (status <> 'SUCCEEDED' OR (element_count IS NOT NULL AND area_error IS NOT NULL))
);

-- NEW TABLE (§7.4). Phase 4's "add or remove a full-span division line -> re-run"
-- MUTATES THE ENGINE INPUT. Without persisting it, a run's inputs are only
-- (floor, tolerance_t), and re-running those inputs would NOT reproduce the run —
-- which breaks the determinism claim and makes Compare Runs misleading.
CREATE TABLE mesh_run_line_edits (
  id           BIGSERIAL PRIMARY KEY,
  mesh_run_id  BIGINT NOT NULL REFERENCES mesh_runs(id) ON DELETE CASCADE,
  axis         CHAR(1) NOT NULL CHECK (axis IN ('X','Y')),
  coordinate   DOUBLE PRECISION NOT NULL,
  edit_type    TEXT    NOT NULL CHECK (edit_type IN ('ADD','REMOVE')),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),

  CONSTRAINT mesh_run_line_edits_unique UNIQUE (mesh_run_id, axis, coordinate, edit_type)
);
-- Reproducibility contract:
--   engine_input = (floor geometry, tolerance_t, line_edits) -> mesh output
-- Same three inputs + same engine_version => byte-identical output. That is what
-- "deterministic engine" has to mean in practice.

CREATE TABLE mesh_points (
  id           BIGSERIAL PRIMARY KEY,
  mesh_run_id  BIGINT  NOT NULL REFERENCES mesh_runs(id) ON DELETE CASCADE,
  local_uid    INTEGER NOT NULL,          -- 1..N within this run; becomes the exported
                                          -- "Unique Name" in Point Object Connectivity
  x            DOUBLE PRECISION NOT NULL,
  y            DOUBLE PRECISION NOT NULL,
  is_original  BOOLEAN NOT NULL DEFAULT false,  -- true if this node coincides with a
                                                -- parsed point (useful for the canvas overlay)

  -- This UNIQUE is not decoration. It is the target of the composite FK below —
  -- Postgres will only let mesh_shells reference (mesh_run_id, local_uid) if that
  -- pair is provably unique.
  CONSTRAINT mesh_points_uid_per_run UNIQUE (mesh_run_id, local_uid)
);

CREATE TABLE mesh_shells (
  id             BIGSERIAL PRIMARY KEY,
  mesh_run_id    BIGINT  NOT NULL REFERENCES mesh_runs(id) ON DELETE CASCADE,
  local_uid      INTEGER NOT NULL,

  -- Corners as local_uid within the same run.
  p1             INTEGER NOT NULL,
  p2             INTEGER NOT NULL,
  p3             INTEGER NOT NULL,
  p4             INTEGER NOT NULL,

  area           DOUBLE PRECISION,

  -- Inherited property SNAPSHOT. Denormalized on purpose: it records what the engine
  -- actually assigned at run time. If slab_props is later corrected, old runs still
  -- show what they exported — which is the point of keeping run history.
  section_name   TEXT NOT NULL,
  thickness_in   DOUBLE PRECISION NOT NULL,

  -- Audit trail for the inheritance decision (Roadmap §4.1 Step 4).
  -- FK to shells(id), not a copied UID string, so the link cannot rot.
  parent_shell_id BIGINT REFERENCES shells(id) ON DELETE SET NULL,

  CONSTRAINT mesh_shells_uid_per_run UNIQUE (mesh_run_id, local_uid),

  -- COMPOSITE FKs: a corner must be a node OF THE SAME RUN.
  -- A plain FK to mesh_points(id) would allow shell in run 7 to cite a node from run 3
  -- and the DB would happily accept it. These four constraints make that impossible.
  CONSTRAINT mesh_shells_p1_fk FOREIGN KEY (mesh_run_id, p1)
    REFERENCES mesh_points(mesh_run_id, local_uid) ON DELETE CASCADE,
  CONSTRAINT mesh_shells_p2_fk FOREIGN KEY (mesh_run_id, p2)
    REFERENCES mesh_points(mesh_run_id, local_uid) ON DELETE CASCADE,
  CONSTRAINT mesh_shells_p3_fk FOREIGN KEY (mesh_run_id, p3)
    REFERENCES mesh_points(mesh_run_id, local_uid) ON DELETE CASCADE,
  CONSTRAINT mesh_shells_p4_fk FOREIGN KEY (mesh_run_id, p4)
    REFERENCES mesh_points(mesh_run_id, local_uid) ON DELETE CASCADE
);
```

**Corner ordering is not enforced and not attempted.** Roadmap §4.1 Step 5 leaves I/J/K/L ordering to the downstream `SortIJKL` (centroid-polar-angle, already hardened). `p1..p4` is therefore an unordered set of four corners, and the schema makes no ordering promise it would then have to keep.

**`mesh_shell_loads` does not exist.** See §7.1 — it was in Roadmap §6 and is removed.

---

## 4. Relationships and behaviour

### 4.1 Cardinality summary

| Parent | Child | Cardinality | Note |
|---|---|---|---|
| `users` | `projects` | 1 : N | |
| `projects` | `floors` | 1 : N | |
| `floors` | `points` / `shells` / `slab_props` / `plan_columns` / `plan_segments` / `p3d_groups` | 1 : N | the as-parsed snapshot |
| `points` | `shells` | 1 : N (×4 roles) | one point is a corner of up to 4 adjacent shells |
| `shells` | `shell_loads` | 1 : N | one row per load pattern |
| `floors` | `mesh_runs` | 1 : N | **the versioning relationship** |
| `mesh_runs` | `mesh_runs` | 0..1 : N | self-referencing lineage via `parent_run_id` |
| `mesh_runs` | `mesh_points` / `mesh_shells` / `mesh_run_line_edits` | 1 : N | |
| `mesh_points` | `mesh_shells` | 1 : N (×4 roles) | scoped to the same run by composite FK |
| `shells` | `mesh_shells` | 1 : N | inheritance audit link |

### 4.2 Delete behaviour — decided once, not per endpoint

| Action | Cascades to | Rule |
|---|---|---|
| Delete user | projects → floors → all geometry and all runs | `CASCADE` throughout |
| Delete project | floors → geometry → runs | `CASCADE` |
| Delete floor | points, shells, shell_loads, slab_props, plan_columns, plan_segments, p3d_groups, mesh_runs → mesh_points, mesh_shells, line_edits | `CASCADE`. **The UI must say "this deletes N mesh runs" before confirming.** |
| Delete mesh run | its points, shells, line edits | `CASCADE`. Child runs survive with `parent_run_id = NULL`. |
| Delete a `point` still used by a shell | — | `RESTRICT`. Blocked. Parsed geometry is deleted as a floor, never piecemeal. |
| Delete a parent `shell` referenced by `mesh_shells` | — | `SET NULL` on the audit link. The old run stays readable, it just loses its provenance pointer. |

There is **no soft delete**. Delete means gone. Adding `deleted_at` to every table would double the WHERE clause on every query for a feature nobody asked for.

### 4.3 Ownership and authorization

Every protected resource resolves to a user by walking up the chain:

```sql
-- Phase 5 acceptance: "a second user account cannot see the first user's projects."
-- Every floor-scoped and run-scoped endpoint runs this guard first.
-- IN:  the JWT's user id, and the floor id from the route (/floors/:floorId/...)
-- OUT: one row if this user owns that floor, zero rows otherwise -> 404, not 403.
--      (404 so the API does not leak the existence of other users' floors.)
SELECT f.id
FROM floors   f
JOIN projects p ON p.id = f.project_id
WHERE f.id = $1 AND p.user_id = $2;

-- For run-scoped routes, one more hop:
SELECT r.id
FROM mesh_runs r
JOIN floors    f ON f.id = r.floor_id
JOIN projects  p ON p.id = f.project_id
WHERE r.id = $1 AND p.user_id = $2;
```

**Rejected alternative:** denormalizing `user_id` onto `floors` and `mesh_runs` to make the check one hop. It would be faster, but it creates a second copy of "who owns this" that can disagree with the first, and the join is on indexed primary keys at this data volume. Correctness over a microsecond.

---

## 5. Indexes and expected volume

```sql
-- Foreign keys are NOT auto-indexed by Postgres. Every FK gets one.
CREATE INDEX ON projects            (user_id);
CREATE INDEX ON floors              (project_id);
CREATE INDEX ON points              (floor_id);
CREATE INDEX ON shells              (floor_id);
CREATE INDEX ON shells              (p1_id); -- and p2_id, p3_id, p4_id:
CREATE INDEX ON shells              (p2_id); --   needed so the RESTRICT check on
CREATE INDEX ON shells              (p3_id); --   points deletion is not a seq scan
CREATE INDEX ON shells              (p4_id);
CREATE INDEX ON shell_loads         (shell_id);
CREATE INDEX ON slab_props          (floor_id);
CREATE INDEX ON plan_columns        (floor_id);
CREATE INDEX ON plan_segments       (floor_id, kind);  -- the engine always filters by kind
CREATE INDEX ON p3d_groups          (floor_id);
CREATE INDEX ON mesh_run_line_edits (mesh_run_id);
CREATE INDEX ON mesh_points         (mesh_run_id);
CREATE INDEX ON mesh_shells         (mesh_run_id);
CREATE INDEX ON mesh_shells         (parent_shell_id);

-- Run History lists runs newest-first for one floor. This is THE hot query of Phase 5.
CREATE INDEX ON mesh_runs (floor_id, created_at DESC);
```

### Volume estimates

| Scenario | `mesh_points` / run | `mesh_shells` / run | 20 runs |
|---|---|---|---|
| Sample floor (`Sample-Input Data.xlsx`) | ~500 | ~450 | ~19 k rows |
| Typical tower floor | ~2 000 | ~1 900 | ~78 k rows |
| Stress case: podium, \|X\|=120, \|Y\|=90 | 10 800 | 10 591 | ~430 k rows |

Comfortable for Postgres. The number that matters is what it would have been *with* `mesh_shell_loads`: the stress case × 4 load patterns adds **~850 k rows of purely derived data** on top. That is the single change that keeps this schema inside Render's free-tier storage. See §7.1.

---

## 6. Schema → export block coverage

Every block the export must write, and where it comes from. **This table is the completeness check** — a block with no source is a bug found at design time instead of in Phase 4.

| `Inputs` block | Role | Source |
|---|---|---|
| `Point Object Connectivity` | rewritten | `mesh_points` (local_uid, x, y) + `floors.story_elev_z` for Z, `floors.story_label` |
| `Floor Object Connectivity` | rewritten | `mesh_shells` (local_uid, p1..p4, area); perimeter computed on the fly |
| `Shell Assignments - Sections` | rewritten | `mesh_shells.section_name` |
| `Shell Loads - Uniform` | rewritten | **derived:** `mesh_shells` → `parent_shell_id` → `shell_loads` |
| `Slab Property Definitions` | pass-through | `slab_props` |
| `Wall Connectivity` | pass-through | `plan_segments WHERE kind='WALL'` (+ `floors.story_elev_z` to re-expand 2 plan points → 4 export points) |
| `Column Object Connectivity` | pass-through | `plan_columns` (+ `story_elev_z` and the story below to re-expand 1 plan point → I/J) |
| `Beam Object Connectivity` | pass-through | `plan_segments WHERE kind='BEAM'` |
| `P3D Group` | pass-through | `p3d_groups` |
| `Extracted Shell Data` | derived downstream | not stored — `Mesh_QA.xlsm` regenerates it |
| ` Elements For Point` | derived downstream | not stored — `Mesh_QA.xlsm` regenerates it |

**Note the re-expansion rows.** Plan reduction is lossy in one specific way: a column stored as one plan point must be written back as `UniquePtI` / `UniquePtJ` at two elevations, and a wall stored as two plan points must be written back as four. The schema keeps `story_elev_z` on `floors` precisely so that inverse is computable. This is worth checking explicitly in Phase 1 — it is the part of plan reduction that is *not* obviously reversible.

The `Shell Loads - Uniform` row is the load derivation:

```sql
-- One row per refined shell per load pattern, generated at export time.
-- No mesh_shell_loads table needed: the load is a pure function of the parent shell.
SELECT  ms.local_uid                AS unique_name,
        sl.load_pattern,
        sl.direction,
        sl.load_ksi
FROM    mesh_shells ms
JOIN    shell_loads sl ON sl.shell_id = ms.parent_shell_id
WHERE   ms.mesh_run_id = $1
ORDER BY ms.local_uid, sl.load_pattern;
```

---

## 7. Changes from Roadmap §6 — and why

Roadmap §6 was a sketch written to communicate shape, not a schema. Seven changes:

### 7.1 Removed `mesh_shell_loads`

Roadmap §6 had `mesh_shell_loads (id, mesh_shell_id FK, load_pattern, direction, load_ksi)`.

Every value in it is a copy of a `shell_loads` row, selected by `parent_shell_id`. It stores **no information that isn't already in the database**, and it is by far the largest table in the design (§5). Removed; the export derives it with the query in §6.

*Cost of the change:* if the inheritance rule ever becomes non-trivial (per-element load reduction, tributary area weighting), this becomes a real table again. That is a Phase 7 concern and a clean migration.

### 7.2 Collapsed `shell_sections` into `shells.section_name`

Roadmap §6 had `shell_sections (shell_id FK, section_name)` — a table with no primary key holding exactly one row per shell. A strict 1:1 side table is a join with no purpose. It is now a NOT NULL column on `shells`.

### 7.3 Merged `walls` + `beams` into `plan_segments (kind)`

**This is the one change worth arguing about**, so here is both sides:

*For merging:* the two tables were byte-identical in structure. Both reduce to two plan points, both obey the same non-degenerate and axis-aligned assertions, and the engine's forced-coordinate harvest wants **all** segments — separate tables force a `UNION` on the hot path and two copies of every CHECK constraint.

*Against merging:* the export writes `Wall Connectivity` and `Beam Object Connectivity` as separate blocks, and `API_SectionCuts` treats walls and beams differently downstream. Separate tables mirror the export layout 1:1.

*Decision:* merge, because the discriminator column handles the export split trivially (`WHERE kind='WALL'`) while the shared validation and the shared harvest query are genuinely simpler. **If the mentor prefers the 1:1-with-export-blocks argument, reverting is a mechanical change** — split the table, duplicate two CHECKs.

### 7.4 Added `rejection_reason`, `validation_warnings`, `parent_run_id`, and `mesh_run_line_edits`

Four gaps in the original, in ascending order of severity:

1. `validation_warnings` — Roadmap §4.2 says aspect-ratio outliers are reported as warnings. There was nowhere to put them.
2. `rejection_reason` — R3 is the project's *stated worst outcome*: a silently wrong mesh. The mitigation is "reject with a named reason." The schema had no column for the reason, so the reason could only ever live in a transient HTTP response.
3. `parent_run_id` — Phase 4 creates a new run from an existing one. Without lineage, run history is a flat list with no record of what was derived from what.
4. **`mesh_run_line_edits` — the important one.** Phase 4's minimum interactivity is "add or remove a full-span division line, then re-run." That edit is an *input to the engine*. If it is not persisted, then re-running `(floor, tolerance_t)` produces a different mesh than the stored one, and the claim that the engine is deterministic becomes untestable against the database. Comparing two runs would also be comparing two things whose inputs differ in a way the app cannot show.

### 7.5 Added `p3d_groups`

The `P3D Group` block is listed as pass-through in Roadmap §3.1 but had no table in §6. Export would have silently dropped it.

### 7.6 Added `floors.bbox_*`, `source_sha256`, `parse_engine_version`

- `bbox_*` is a deliberate denormalization: the floor boundary contributes forced lines on **every** run (Roadmap §4.1 Step 1), and it never changes after upload. Computing it from `points` per run is a scan for a value that is immutable.
- `source_sha256` supports the Phase 4 round-trip acceptance test and duplicate-upload warnings.
- `parse_engine_version` mirrors `mesh_runs.engine_version`. Without it, a parser fix mid-build leaves no way to identify which stored floors predate it.

### 7.7 Replaced UID strings with real foreign keys

`shells.p1..p4` and `mesh_shells.parent_shell_uid` were UID text in the sketch. They are now `BIGINT` FKs (`p1_id..p4_id`, `parent_shell_id`), so referential integrity is the database's job rather than the parser's good intentions.

---

## 8. Challenges and shortcomings

*Step 4 asks explicitly for the structure of the data **and** its possible challenges or shortcomings. These are the ones I know about.*

### 8.1 Relational rows vs. a JSONB blob for mesh geometry

The honest alternative to `mesh_points` + `mesh_shells` is one `mesh_runs.result JSONB` column holding the whole engine response. It would be simpler, faster to write, and the app never queries an individual mesh element — it always loads the whole run for the canvas.

**Chosen relational anyway**, for two reasons: Springboard grades a database-driven application, and a JSONB blob is a file store wearing a database costume; and the composite FKs in §3.4 catch a real class of engine bug (a shell citing a node that does not exist) that a blob cannot.

**The shortcoming is real:** loading a 10 000-element run means 10 000 + 10 800 rows over the wire to draw one canvas. If Phase 2's Konva performance work (R5) shows the DB round-trip is the bottleneck rather than the rendering, the escape hatch is a cached JSONB projection of the run alongside the rows — not a schema rewrite.

### 8.2 The mesh payload dominates storage

`mesh_points` and `mesh_shells` are >99% of all rows in the database. Every other table is in the hundreds. Free-tier Postgres on Render is a bounded resource, and nothing currently prunes run history.

*Mitigation, not yet built:* a per-floor run cap (keep the N most recent plus any run that has been exported), or a "prune runs" action in the UI. **Not in the 63 h budget** — noted here so it is a known limit rather than a surprise at demo time.

### 8.3 The database cannot enforce the tolerance rule

R4 says every coordinate comparison goes through one tolerance-aware comparator, never `==`. **The database has no way to express that.** A `UNIQUE (mesh_run_id, x, y)` constraint would compare floats exactly and is therefore worse than useless — it would pass on two nodes 0.0001 in apart, which is exactly the duplicate the tolerance rule exists to prevent.

*Consequence:* node de-duplication is an engine invariant, not a database invariant, and it needs a pytest case rather than a constraint. This asymmetry is worth stating out loud, because "the DB will catch it" is the wrong instinct here.

### 8.4 The schema assumes one story per floor row

`floors` is the tenant of all geometry. Multi-story batch processing is out of scope (Roadmap §8), and that assumption is now baked into every FK. Supporting it later means inserting a `models` table above `floors` and re-pointing the pass-through tables (`slab_props`, `p3d_groups`) that are really model-level, not story-level, properties. Known and accepted; the alternative is building a level of hierarchy today for a feature explicitly deferred.

### 8.5 `plan_segments` exists before the data does

R2: the sample export predates the `Beam Object Connectivity` block. The table can be written and unit-tested now, but until a current export arrives, `kind='BEAM'` rows only ever come from synthetic fixtures. The schema is not the risk; the untested read path is.

### 8.6 Plan reduction is lossy, and export has to invert it

Covered in §6: columns and walls are stored reduced, and the export must re-expand them using `story_elev_z`. The schema supports it, but the inverse is an assumption, not a stored fact — if a real export ever has a column whose I and J sit at non-adjacent stories, the re-expansion is wrong and nothing in the database would notice. Phase 1 acceptance criterion 5 (persist → re-read → re-serialize identical) is what has to catch this.

### 8.7 Concurrency is not modelled

One user, one browser tab is assumed. Two tabs re-running the same floor produce two independent runs, which is harmless. But two tabs deleting the same project produce one success and one confusing error. No optimistic-locking or version column. Acceptable for a single-user engineering tool; would not be for a team tool.

---

## 9. Questions for the mentor

1. **§7.3** — walls and beams merged into `plan_segments` with a `kind` discriminator, or kept as two tables mirroring the export blocks 1:1? I chose merge for shared validation and a single harvest query; I want the other argument made properly.
2. **§8.1** — relational `mesh_points` / `mesh_shells` vs. a JSONB result blob. I chose relational partly because the capstone is graded on database work. Is that a defensible engineering reason or a grading-driven one dressed up as an engineering one?
3. **§4.3** — 3-hop ownership join on every request vs. denormalizing `user_id` onto `floors` and `mesh_runs`. At what data volume does your answer change?
4. **§8.2** — is an unbounded run history acceptable for a capstone demo, or should a prune mechanism come out of the Phase 5 budget?
5. **§8.3** — is there a Postgres-side way to express tolerance-based node uniqueness that I am not seeing (an exclusion constraint over a rounded expression?), or is "this is an engine invariant, tested in pytest" the right answer?

---

## 10. Migration order

Tables must be created in dependency order. This is also the migration file order for Phase 0.

```
00  CREATE EXTENSION IF NOT EXISTS citext;   -- required by users.email; must run first
01  users
02  projects
03  floors
04  points
05  shells                 (FK -> points)
06  shell_loads            (FK -> shells)
07  slab_props
08  plan_columns
09  plan_segments
10  p3d_groups
11  mesh_runs              (self-FK -> mesh_runs)
12  mesh_run_line_edits
13  mesh_points
14  mesh_shells            (composite FK -> mesh_points, FK -> shells)
15  indexes
```

---

## 11. Verification status

This schema is not a diagram — it has been executed. Every `CREATE TABLE` and `CREATE INDEX` block in §3 and §5 was run verbatim against **PostgreSQL 16.13**, in the §10 order, with no errors: 14 tables, 18 indexes.

The constraint behaviour claimed in this document was then tested with real inserts and deletes. Each of the following was confirmed:

| # | Claim | Result |
|---|---|---|
| 1 | `CITEXT` email makes `Qusay@X.com` and `qusay@x.com` the same account | duplicate rejected |
| 2 | A degenerate segment (both plan points identical) cannot be stored | `plan_segments_non_degenerate` fired |
| 3 | A skewed segment cannot be stored in the MVP schema | `plan_segments_axis_aligned` fired |
| 4 | A valid axis-aligned wall and beam store cleanly, sharing a UID across kinds | accepted |
| 5 | A `REJECTED` run with no named reason cannot exist (R3) | `mesh_runs_rejection_has_reason` fired |
| 6 | A `SUCCEEDED` run with no metrics cannot exist | `mesh_runs_success_has_metrics` fired |
| 7 | A mesh shell cannot cite a node belonging to a different run | composite FK `mesh_shells_p2_fk` fired |
| 8 | `axis` outside {X, Y} is rejected on line edits | CHECK fired |
| 9 | The §6 load-derivation query returns one row per element per pattern | 2 rows, correct values |
| 10 | The §4.3 ownership guard returns the floor for its owner and nothing for another user | 1 row / 0 rows |
| 11 | Deleting a parent run nulls the child's `parent_run_id` instead of deleting the child | child survived, FK nulled |
| 12 | Deleting a point still used as a shell corner is blocked | `RESTRICT` fired |
| 13 | Deleting a floor cascades all geometry and all runs to zero | all child tables empty |

The one thing this does **not** verify is §8.3: the tolerance rule is an engine invariant the database cannot express, and it needs a pytest case in Phase 3, not a constraint.

---

## 12. Changes 2026-10-16 — forced by the full Access export

The DDL as built is `floor-mesh-tool\backend\db\001_schema.sql`. It applies §3 as written
except these four changes. Each is forced by the data, not a redesign.

| # | Change | Why |
|---|---|---|
| C1 | `shells.p1_id..p4_id` → table `shell_vertices(shell_id, seq, point_id)`, PK `(shell_id, seq)` | a coarse slab has up to 123 vertices; four columns cannot hold it |
| C2 | new table `floor_issues(floor_id, severity REJECTION/WARNING, kind, etabs_uid, reason)` | the parser's named rejections and warnings had nowhere to live; a re-read floor lost them |
| C3 | `mesh_runs` + `target_size_in`, `params JSONB`, `auto_tuned`, `metrics JSONB`, `tuning JSONB`, `explanation`, `explanation_provider` | the engine has more inputs than `tolerance_t`; without all of them stored a run is not reproducible |
| C4 | pass-through `plan_columns.section, pt_i_uid, pt_j_uid`, `plan_segments.pt_uids TEXT[]`, `slab_props.modeling_type`, `floors.story_order, schema_version`, `shells.diaphragm, computed_area` | export fidelity and the DriftRecorder filter |

Behaviour change: `shell_vertices.point_id` is checked **at commit**
(`DEFERRABLE INITIALLY DEFERRED`), not `RESTRICT`. With a vertex table, a floor delete
cascades to points and shells in an order Postgres chooses, and an immediate check refused
the delete. Deleting a single still-used point is still refused at commit.

Now 16 tables. §11's tests 1–13 still describe the constraints; claim 12 now fires at commit
instead of immediately. Re-verified by `backend/tests/api.test.js` (upload, round-trip,
cascade delete, ownership 404) on PostgreSQL 16.

---

*Related documents: `Capstone_Roadmap.md` (build plan; §6 is kept in sync from this file) · `Capstone_Step3_Frontend_Flow.html` (Step 3 — frontend control flow and UI components).*
