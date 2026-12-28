-- ===========================================================================
-- 001_schema.sql  -  Floor Mesh Tool database, applied as one migration.
--
-- SOURCE: Capstone_Step4_Database_Model.md (canonical). Applied as written,
-- EXCEPT the four changes below, each forced by the 2026-10-16 Access export
-- and each recorded in that document's change log:
--
--   C1  shells.p1_id..p4_id  ->  shell_vertices(shell_id, seq, point_id)
--       A coarse slab is an N-sided polygon (up to 123 vertices on this
--       building). Four FK columns cannot hold it.
--   C2  floor_issues  -  the parser's rejections and validation_warnings had
--       no table. Without one, a re-read floor loses them and the UI cannot
--       show why a wall is missing from the mesh.
--   C3  mesh_runs gains params JSONB, metrics JSONB, tuning JSONB and the AI
--       explanation columns. The engine now has more than one input
--       (target size, two tolerances, exclusions); tolerance_t alone cannot
--       reproduce a run, which would break the reproducibility contract.
--   C4  pass-through columns: plan_columns.section / pt_i_uid / pt_j_uid and
--       plan_segments.pt_uids - export needs the original ETABS joint names.
--
-- Rules that apply everywhere (Step 4 §2): BIGSERIAL surrogate keys,
-- DOUBLE PRECISION coordinates, TIMESTAMPTZ defaults, every FK indexed with an
-- explicit ON DELETE, TEXT + CHECK instead of ENUM.
-- ===========================================================================

CREATE EXTENSION IF NOT EXISTS citext;

-- ---------------------------------------------------------------- account layer
CREATE TABLE IF NOT EXISTS users (
  id             BIGSERIAL PRIMARY KEY,
  email          CITEXT      NOT NULL UNIQUE,   -- case-insensitive: A@x.com = a@x.com
  password_hash  TEXT        NOT NULL,          -- bcrypt output, never the password
  created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS projects (
  id           BIGSERIAL PRIMARY KEY,
  user_id      BIGINT      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name         TEXT        NOT NULL,
  description  TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT projects_unique_name_per_user UNIQUE (user_id, name)
);

CREATE TABLE IF NOT EXISTS floors (
  id                   BIGSERIAL PRIMARY KEY,
  project_id           BIGINT      NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  story_label          TEXT        NOT NULL,   -- "L06 (T3)" - the tower-suffix convention
  story_elev_z         DOUBLE PRECISION NOT NULL,
  story_order          INTEGER     NOT NULL DEFAULT 0,  -- position in Story Definitions (top = 0)
  source_filename      TEXT        NOT NULL,
  source_sha256        TEXT        NOT NULL,
  parse_engine_version TEXT        NOT NULL,
  schema_version       TEXT        NOT NULL,
  bbox_x_min           DOUBLE PRECISION NOT NULL,
  bbox_x_max           DOUBLE PRECISION NOT NULL,
  bbox_y_min           DOUBLE PRECISION NOT NULL,
  bbox_y_max           DOUBLE PRECISION NOT NULL,
  uploaded_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  -- one upload of one file gives each story once
  CONSTRAINT floors_story_per_upload UNIQUE (project_id, source_sha256, story_label)
);

-- ---------------------------------------------------------------- as-parsed layer
CREATE TABLE IF NOT EXISTS points (
  id         BIGSERIAL PRIMARY KEY,
  floor_id   BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  etabs_uid  TEXT   NOT NULL,
  label      TEXT,
  x          DOUBLE PRECISION NOT NULL,
  y          DOUBLE PRECISION NOT NULL,
  z          DOUBLE PRECISION NOT NULL,     -- export fidelity only
  CONSTRAINT points_uid_per_floor UNIQUE (floor_id, etabs_uid)
);

CREATE TABLE IF NOT EXISTS shells (
  id             BIGSERIAL PRIMARY KEY,
  floor_id       BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  etabs_uid      TEXT   NOT NULL,
  label          TEXT,
  section_name   TEXT,                       -- NULL = no assignment found (a parse warning)
  diaphragm      TEXT,
  area           DOUBLE PRECISION,           -- as REPORTED by ETABS
  computed_area  DOUBLE PRECISION,           -- shoelace of the vertices
  perimeter      DOUBLE PRECISION,
  CONSTRAINT shells_uid_per_floor UNIQUE (floor_id, etabs_uid)
);

-- C1: the polygon, one row per vertex, in perimeter order.
CREATE TABLE IF NOT EXISTS shell_vertices (
  shell_id   BIGINT  NOT NULL REFERENCES shells(id) ON DELETE CASCADE,
  seq        INTEGER NOT NULL CHECK (seq >= 1),
  -- DEFERRED to commit, not RESTRICT: deleting a floor cascades to BOTH points
  -- and shells in one statement, and Postgres runs those cascades in an order
  -- it chooses. An immediate check can fire while the vertex rows still exist
  -- and refuse the whole delete (seen in the API test, 2026-10-16). Checked at
  -- commit, the floor delete succeeds, and deleting one point a shell still
  -- uses is still refused.
  point_id   BIGINT  NOT NULL,
  PRIMARY KEY (shell_id, seq)
);

CREATE TABLE IF NOT EXISTS shell_loads (
  id            BIGSERIAL PRIMARY KEY,
  shell_id      BIGINT NOT NULL REFERENCES shells(id) ON DELETE CASCADE,
  load_pattern  TEXT   NOT NULL,
  direction     TEXT   NOT NULL,
  load_ksi      DOUBLE PRECISION NOT NULL,
  CONSTRAINT shell_loads_unique UNIQUE (shell_id, load_pattern, direction)
);

CREATE TABLE IF NOT EXISTS slab_props (
  id            BIGSERIAL PRIMARY KEY,
  floor_id      BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  section_name  TEXT   NOT NULL,
  thickness_in  DOUBLE PRECISION NOT NULL,
  material      TEXT   NOT NULL,
  modeling_type TEXT,                        -- e.g. Shell-Thin (carried for export)
  CONSTRAINT slab_props_section_per_floor UNIQUE (floor_id, section_name)
);

CREATE TABLE IF NOT EXISTS plan_columns (
  id         BIGSERIAL PRIMARY KEY,
  floor_id   BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  etabs_uid  TEXT   NOT NULL,
  label      TEXT,
  section    TEXT,                           -- C4
  x          DOUBLE PRECISION NOT NULL,
  y          DOUBLE PRECISION NOT NULL,
  pt_i_uid   TEXT,                           -- C4 pass-through
  pt_j_uid   TEXT,
  CONSTRAINT plan_columns_uid_per_floor UNIQUE (floor_id, etabs_uid)
);

CREATE TABLE IF NOT EXISTS plan_segments (
  id         BIGSERIAL PRIMARY KEY,
  floor_id   BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  kind       TEXT   NOT NULL CHECK (kind IN ('WALL','BEAM')),
  etabs_uid  TEXT   NOT NULL,
  label      TEXT,
  x1         DOUBLE PRECISION NOT NULL,
  y1         DOUBLE PRECISION NOT NULL,
  x2         DOUBLE PRECISION NOT NULL,
  y2         DOUBLE PRECISION NOT NULL,
  pt_uids    TEXT[] NOT NULL DEFAULT '{}',   -- C4 pass-through
  CONSTRAINT plan_segments_non_degenerate CHECK (x1 <> x2 OR y1 <> y2),
  -- MVP is axis-aligned only. The parser SNAPS near-axis segments (0.01 in)
  -- before insert, so this exact-equality check holds; skew is rejected upstream.
  CONSTRAINT plan_segments_axis_aligned CHECK (x1 = x2 OR y1 = y2),
  CONSTRAINT plan_segments_uid_per_floor UNIQUE (floor_id, kind, etabs_uid)
);

-- The columns of a P3D model export, per story: {"P02": {"columns": [...], "rejected": [...]}, ...}.
-- Rows are kept: a mesh run stores the id of the list it used (mesh_runs.params -> columns).
CREATE TABLE IF NOT EXISTS column_lists (
  id              BIGSERIAL PRIMARY KEY,
  project_id      BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  source_filename TEXT   NOT NULL,
  source_sha256   TEXT   NOT NULL,
  stories         JSONB  NOT NULL,
  uploaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT column_lists_once_per_file UNIQUE (project_id, source_sha256)
);

-- The slab openings of an ETABS text model, per story: {"P02": {"openings": [{uid, vertices}], "unread": [...]}, ...}.
-- Rows are kept: a mesh run stores the id of the list it used (mesh_runs.params -> openings).
CREATE TABLE IF NOT EXISTS opening_lists (
  id              BIGSERIAL PRIMARY KEY,
  project_id      BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  source_filename TEXT   NOT NULL,
  source_sha256   TEXT   NOT NULL,
  stories         JSONB  NOT NULL,
  uploaded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT opening_lists_once_per_file UNIQUE (project_id, source_sha256)
);

CREATE TABLE IF NOT EXISTS p3d_groups (
  id           BIGSERIAL PRIMARY KEY,
  floor_id     BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  label        TEXT   NOT NULL,
  group_index  INTEGER NOT NULL,
  CONSTRAINT p3d_groups_label_per_floor UNIQUE (floor_id, label)
);

-- C2: what the parser rejected (not in the model) or warned about (in it, looks wrong)
CREATE TABLE IF NOT EXISTS floor_issues (
  id         BIGSERIAL PRIMARY KEY,
  floor_id   BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  severity   TEXT   NOT NULL CHECK (severity IN ('REJECTION','WARNING')),
  kind       TEXT   NOT NULL,
  etabs_uid  TEXT,
  reason     TEXT   NOT NULL
);

-- ---------------------------------------------------------------- run layer
CREATE TABLE IF NOT EXISTS mesh_runs (
  id                  BIGSERIAL PRIMARY KEY,
  floor_id            BIGINT NOT NULL REFERENCES floors(id) ON DELETE CASCADE,
  parent_run_id       BIGINT REFERENCES mesh_runs(id) ON DELETE SET NULL,
  tolerance_t         DOUBLE PRECISION NOT NULL CHECK (tolerance_t >= 0),  -- = snap_tol
  target_size_in      DOUBLE PRECISION NOT NULL CHECK (target_size_in > 0),
  params              JSONB  NOT NULL DEFAULT '{}'::jsonb,   -- C3: every engine input
  auto_tuned          BOOLEAN NOT NULL DEFAULT false,
  status              TEXT NOT NULL
                        CHECK (status IN ('PENDING','RUNNING','SUCCEEDED','REJECTED','FAILED')),
  rejection_reason    TEXT,
  element_count       INTEGER,
  area_error          DOUBLE PRECISION,
  metrics             JSONB,                                  -- C3
  tuning              JSONB,                                  -- C3: the search trials
  validation_warnings JSONB NOT NULL DEFAULT '[]'::jsonb,
  explanation         TEXT,                                   -- C3: AI plain-English summary
  explanation_provider TEXT,
  engine_version      TEXT NOT NULL,
  created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT mesh_runs_rejection_has_reason
    CHECK (status <> 'REJECTED' OR rejection_reason IS NOT NULL),
  CONSTRAINT mesh_runs_success_has_metrics
    CHECK (status <> 'SUCCEEDED' OR (element_count IS NOT NULL AND area_error IS NOT NULL))
);

CREATE TABLE IF NOT EXISTS mesh_run_line_edits (
  id           BIGSERIAL PRIMARY KEY,
  mesh_run_id  BIGINT NOT NULL REFERENCES mesh_runs(id) ON DELETE CASCADE,
  axis         CHAR(1) NOT NULL CHECK (axis IN ('X','Y')),
  coordinate   DOUBLE PRECISION NOT NULL,
  edit_type    TEXT    NOT NULL CHECK (edit_type IN ('ADD','REMOVE')),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT mesh_run_line_edits_unique UNIQUE (mesh_run_id, axis, coordinate, edit_type)
);

CREATE TABLE IF NOT EXISTS mesh_points (
  id           BIGSERIAL PRIMARY KEY,
  mesh_run_id  BIGINT  NOT NULL REFERENCES mesh_runs(id) ON DELETE CASCADE,
  local_uid    INTEGER NOT NULL,
  x            DOUBLE PRECISION NOT NULL,
  y            DOUBLE PRECISION NOT NULL,
  is_original  BOOLEAN NOT NULL DEFAULT false,
  CONSTRAINT mesh_points_uid_per_run UNIQUE (mesh_run_id, local_uid)
);

CREATE TABLE IF NOT EXISTS mesh_shells (
  id             BIGSERIAL PRIMARY KEY,
  mesh_run_id    BIGINT  NOT NULL REFERENCES mesh_runs(id) ON DELETE CASCADE,
  local_uid      INTEGER NOT NULL,
  p1             INTEGER NOT NULL,
  p2             INTEGER NOT NULL,
  p3             INTEGER NOT NULL,
  p4             INTEGER NOT NULL,
  area           DOUBLE PRECISION,
  section_name   TEXT,
  thickness_in   DOUBLE PRECISION,
  parent_shell_id BIGINT REFERENCES shells(id) ON DELETE SET NULL,
  CONSTRAINT mesh_shells_uid_per_run UNIQUE (mesh_run_id, local_uid),
  -- composite FKs: a corner must be a node OF THE SAME RUN
  CONSTRAINT mesh_shells_p1_fk FOREIGN KEY (mesh_run_id, p1) REFERENCES mesh_points(mesh_run_id, local_uid) ON DELETE CASCADE,
  CONSTRAINT mesh_shells_p2_fk FOREIGN KEY (mesh_run_id, p2) REFERENCES mesh_points(mesh_run_id, local_uid) ON DELETE CASCADE,
  CONSTRAINT mesh_shells_p3_fk FOREIGN KEY (mesh_run_id, p3) REFERENCES mesh_points(mesh_run_id, local_uid) ON DELETE CASCADE,
  CONSTRAINT mesh_shells_p4_fk FOREIGN KEY (mesh_run_id, p4) REFERENCES mesh_points(mesh_run_id, local_uid) ON DELETE CASCADE
);

-- ---------------------------------------------------------------- indexes (FKs are NOT auto-indexed)
CREATE INDEX IF NOT EXISTS projects_user_idx        ON projects (user_id);
CREATE INDEX IF NOT EXISTS floors_project_idx       ON floors (project_id);
CREATE INDEX IF NOT EXISTS points_floor_idx         ON points (floor_id);
CREATE INDEX IF NOT EXISTS shells_floor_idx         ON shells (floor_id);
CREATE INDEX IF NOT EXISTS shell_vertices_point_idx ON shell_vertices (point_id);
CREATE INDEX IF NOT EXISTS shell_loads_shell_idx    ON shell_loads (shell_id);
CREATE INDEX IF NOT EXISTS slab_props_floor_idx     ON slab_props (floor_id);
CREATE INDEX IF NOT EXISTS plan_columns_floor_idx   ON plan_columns (floor_id);
CREATE INDEX IF NOT EXISTS plan_segments_floor_idx  ON plan_segments (floor_id, kind);
CREATE INDEX IF NOT EXISTS p3d_groups_floor_idx     ON p3d_groups (floor_id);
CREATE INDEX IF NOT EXISTS floor_issues_floor_idx   ON floor_issues (floor_id);
CREATE INDEX IF NOT EXISTS mesh_runs_parent_idx     ON mesh_runs (parent_run_id);
CREATE INDEX IF NOT EXISTS mesh_runs_history_idx    ON mesh_runs (floor_id, created_at DESC);
CREATE INDEX IF NOT EXISTS line_edits_run_idx       ON mesh_run_line_edits (mesh_run_id);
CREATE INDEX IF NOT EXISTS mesh_points_run_idx      ON mesh_points (mesh_run_id);
CREATE INDEX IF NOT EXISTS mesh_shells_run_idx      ON mesh_shells (mesh_run_id);
CREATE INDEX IF NOT EXISTS mesh_shells_parent_idx   ON mesh_shells (parent_shell_id);

-- ---------------------------------------------------------------- converge older databases
-- Every statement above is IF NOT EXISTS, so a database created by an earlier
-- version would keep its old shape. These bring it to the current one.
ALTER TABLE slab_props ADD COLUMN IF NOT EXISTS modeling_type TEXT;
-- openings the .accdb export names without a shape; NULL = the floor was stored before this was counted
ALTER TABLE floors ADD COLUMN IF NOT EXISTS unshaped_openings INTEGER;
ALTER TABLE shell_vertices DROP CONSTRAINT IF EXISTS shell_vertices_point_id_fkey;
ALTER TABLE shell_vertices ADD CONSTRAINT shell_vertices_point_id_fkey
  FOREIGN KEY (point_id) REFERENCES points(id) DEFERRABLE INITIALLY DEFERRED;
