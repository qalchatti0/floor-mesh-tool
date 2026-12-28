# Floor Mesh Tool — API Plan (Springboard Capstone Step 5)

Author: Qusay Al Chatti · Date: 2026-11-03 · Status: describes the API **as built** (backend in `floor-mesh-tool/backend/src/routes/index.js`), not a speculative plan.

## Contents
1. [Approach](#1-approach)
2. [Rules every endpoint follows](#2-rules-every-endpoint-follows)
3. [Endpoints](#3-endpoints)
4. [Screen → route map](#4-screen--route-map)
5. [Internal API: Node → Python mesh service](#5-internal-api-node--python-mesh-service)
6. [Design decisions to defend](#6-design-decisions-to-defend)
7. [Deliberately not provided](#7-deliberately-not-provided)
8. [Review findings (2026-11-03)](#8-review-findings-2026-11-03)
9. [Questions for the mentor](#9-questions-for-the-mentor)

---

## 1. Approach

**REST, not GraphQL.** The data is a strict ownership tree — user → project → floor → mesh run — and every screen reads one node of that tree plus its children. REST URLs map one-to-one onto that tree; GraphQL's strength (clients choosing fields across many related types) buys nothing here and adds a schema layer to maintain.

Three services talk to each other:

| Service | Role | Talks to |
|---|---|---|
| React (Vite) | Screens, plan canvas, edits | Node API only |
| Node / Express | Auth, ownership, CRUD, .accdb parsing, .xlsx export, AI explanation | PostgreSQL, mesh service |
| Python / FastAPI | Stateless meshing engine | Nobody — answers Node only |

The browser never calls the mesh service. Node is the single gate for auth and storage.

[↑ Contents](#contents)

## 2. Rules every endpoint follows

- **Base path:** `/api`. In production Node also serves the React build from the same origin, so no CORS in production; in development CORS allows `http://localhost:5173` with credentials.
- **Auth:** a JWT in an `httpOnly`, `sameSite=lax` cookie named `jwt`, valid 3 days. React never touches the token; the browser sends it automatically.
- **Body format:** JSON in, JSON out. Exceptions: the upload (multipart) and the export (an .xlsx file).
- **Error shape:** always `{ "error": "message", "details"?: [...] }`. A 500 never leaks internals — the message is just `internal error`.
- **Ownership = authorization.** Every protected query joins back to `projects.user_id`. Another user's project, floor or run answers **404, not 403**, so the API never confirms that someone else's record exists.
- **Ids:** path ids must be positive integers; anything else is a 404 before the database is touched.

| Status | Meaning here |
|---|---|
| 200 / 201 / 204 | OK / created / deleted (no body) |
| 400 | Bad input — named reason in `error` |
| 401 | No cookie, expired or tampered token |
| 404 | Not found **or not yours** |
| 409 | Duplicate (e.g. email already registered) |
| 413 | Upload over 60 MB |

[↑ Contents](#contents)

## 3. Endpoints

### 3.1 Public

| Method | Route | Body / query | Returns | Notes |
|---|---|---|---|---|
| GET | `/api/health` | — | `{ ok, db, mesh_service, engine_version }` | 503 if the database is down; reports the mesh service without failing on it |
| POST | `/api/auth/register` | `{ email, password }` | 201 `{ user: {id, email} }` + cookie | Email format checked; password ≥ 8 chars; bcrypt hash |
| POST | `/api/auth/login` | `{ email, password }` | `{ user }` + cookie | Wrong password and unknown email give the **same** message |
| POST | `/api/auth/logout` | — | `{ ok: true }` | Overwrites the cookie with an expired one |

### 3.2 Protected — everything below runs `requireAuth` first

**Session**

| Method | Route | Returns | Notes |
|---|---|---|---|
| GET | `/api/auth/me` | `{ user }` | React calls this on load to restore the session |

**Projects**

| Method | Route | Body | Returns |
|---|---|---|---|
| GET | `/api/projects` | — | `{ projects: [{id, name, description, created_at, floor_count}] }`, newest first |
| POST | `/api/projects` | `{ name, description? }` | 201 `{ project }` — name required |
| GET | `/api/projects/:projectId` | — | `{ project, floors: [...] }` |
| PATCH | `/api/projects/:projectId` | `{ name?, description? }` | `{ project }` — only the fields sent change |
| DELETE | `/api/projects/:projectId` | — | 204 — cascades to floors and runs |

**Upload (creates floors)**

| Method | Route | Body | Returns |
|---|---|---|---|
| POST | `/api/projects/:projectId/uploads` | multipart: `file` = ETABS .accdb export; optional `stories=P03,L02` | 201 `{ floors: [{id, story_label, shells, columns, segments, rejections, warnings}] }` |

The upload is the whole parse pipeline in one request: file bytes → ETABS tables → plan reduction → one floor per story → saved in one transaction (all stories or none). A file that is not a usable ETABS export is a 400 with the named problems in `details`.

**Floors**

| Method | Route | Returns |
|---|---|---|
| GET | `/api/floors/:floorId` | `{ floor }` — points, shells, plan columns, wall/beam segments, slab properties, rejections, warnings |
| DELETE | `/api/floors/:floorId` | 204 — cascades to its runs |

Floors have no create or update route: a floor is only ever created by parsing an upload, and the as-parsed geometry is never edited (Step 4 invariant).

**Mesh runs**

| Method | Route | Body / query | Returns |
|---|---|---|---|
| GET | `/api/floors/:floorId/mesh-runs` | `?page=0` | `{ runs: [...summary], page }` — 20 per page, newest first |
| POST | `/api/floors/:floorId/mesh-runs` | `{ params, auto_tune?, parent_run_id? }` | 201 `{ run }` |
| GET | `/api/mesh-runs/compare` | `?a=<runId>&b=<runId>` | `{ a, b }` — params, metrics, warning count; both runs must be on the same floor |
| GET | `/api/mesh-runs/:runId` | — | `{ run }` — params, metrics, nodes, elements, line edits, explanation |
| DELETE | `/api/mesh-runs/:runId` | — | 204 |
| GET | `/api/mesh-runs/:runId/export.xlsx` | — | .xlsx download in ETABS table format — succeeded runs only |
| POST | `/api/mesh-runs/:runId/explain` | — | `{ explanation, provider, model }` — plain-English summary of the run's warnings |

`params` accepts only known keys; anything else is dropped:

```json
{
  "target_size": 400,
  "snap_tol": 150,
  "wall_snap_tol": 40,
  "min_keep_fraction": 0.5,
  "exclude_sections": [],
  "exclude_column_sections": ["DriftRecorder"],
  "exclude_column_uids": [],
  "line_edits": [{ "axis": "X", "coordinate": 100, "edit_type": "ADD" }]
}
```

`parent_run_id` records "this run is an edit of that one", so the history is a lineage, not a flat list. A parent from another floor is a 400.

[↑ Contents](#contents)

## 4. Screen → route map

The Step 5 brief asks "what route do we need to *view all teams* / *add a player*". The same question, for this app:

| User wants to… | Screen | Route(s) |
|---|---|---|
| Sign up / log in / log out | Auth | `POST /auth/register`, `POST /auth/login`, `POST /auth/logout` |
| Stay logged in after refresh | (app load) | `GET /auth/me` |
| See all my projects | Projects | `GET /projects` |
| Start a project | Projects | `POST /projects` |
| Rename / delete a project | Project | `PATCH`, `DELETE /projects/:id` |
| Load an ETABS model | Project | `POST /projects/:id/uploads` |
| See a project's floors | Project | `GET /projects/:id` |
| View a floor plan | Floor | `GET /floors/:id` |
| Mesh the floor | Floor | `POST /floors/:id/mesh-runs` |
| Add / remove a grid line and re-run | Floor | `POST /floors/:id/mesh-runs` with `line_edits` + `parent_run_id` |
| See past runs | Floor | `GET /floors/:id/mesh-runs` |
| Open one run | Floor | `GET /mesh-runs/:id` |
| Compare two runs | Floor | `GET /mesh-runs/compare?a=&b=` |
| Explain the warnings | Floor | `POST /mesh-runs/:id/explain` |
| Download for ETABS | Floor | `GET /mesh-runs/:id/export.xlsx` |

[↑ Contents](#contents)

## 5. Internal API: Node → Python mesh service

The React app never calls it — only Node does. Stateless: no database, no auth, no files. **But it is publicly reachable once deployed** (see §8).

| Method | Route | Body | Returns |
|---|---|---|---|
| GET | `/health` | — | `{ ok: true, engine_version }` |
| POST | `/mesh` | `{ floor, params, auto_tune }` | the mesh result: status, nodes, elements, metrics, warnings — or a named rejection reason |

Pydantic validates the body (e.g. `target_size` > 0 and ≤ 5000 in; a shell needs ≥ 3 vertices). Node calls it through one file, `services/meshClient.js`, with a 120 s timeout.

[↑ Contents](#contents)

## 6. Design decisions to defend

1. **Cookie, not `Authorization` header.** An `httpOnly` cookie cannot be read by page scripts, so a script injection cannot steal the token. Cost: logout cannot revoke a token early — it stays valid until expiry. Accepted for a single-user engineering tool.
2. **404 instead of 403 for other users' records.** 403 would confirm the record exists.
3. **A failed mesh is still a 201.** If the engine rejects the floor, or the mesh service is down, the run is saved with status `FAILED` and the named reason. The request succeeded in *recording a run*; the history then shows why it failed instead of losing it.
4. **Runs are append-only.** An edit is a new run pointing at its parent, never an update. That keeps every exported file reproducible from its stored inputs. Only the AI explanation is attached afterwards.
5. **Upload is one transaction.** A failure on story 9 must not leave stories 1–8 half-saved.
6. **`/mesh-runs/compare` is declared before `/mesh-runs/:runId`** so Express does not read the word "compare" as an id.
7. **AI explanation degrades gracefully.** With no API key, or if the provider fails, the route answers `provider: "none"` and the UI shows the raw warnings. The app never depends on the AI to work.

[↑ Contents](#contents)

## 7. Deliberately not provided

| Not built | Why |
|---|---|
| Edit a floor's geometry | As-parsed data is the fixed reference every run is measured against |
| Edit a mesh run | Append-only, see §6.4 |
| Drag / split / merge elements | Out of capstone scope (Phase 7) |
| Multi-story batch meshing | Out of capstone scope |
| Password reset, roles, sharing between users | Single-user tool; not needed for the graded requirements |
| GraphQL | See §1 |

[↑ Contents](#contents)

## 8. Review findings (2026-11-03)

The plan above was checked route by route against the controllers and models.

- **Fixed:** `GET /mesh-runs/compare?a=abc` reached PostgreSQL with a non-numeric id and came back as a 500. Query values bypass the router's path-id check. The controller now answers 400 for a missing or non-numeric `a` or `b`, and a test was added. *Written, not run* (no PostgreSQL on the machine used for the edit).
- **Open — needs a decision:** `render.yaml` deploys the mesh service as a public `web` service with no auth. Anyone with its URL can `POST /mesh`. It holds no data, so nothing leaks, but it can be used to burn the free tier's compute. Options: a shared-secret header that only Node sends (small change), Render's private service type (not on the free plan), or accept it for a demo.
- **Known, left as is:** `PATCH /projects/:id` cannot clear a description by sending `null` — `null` means "unchanged". Sending `""` clears it. Minor; documented here instead of changed.

[↑ Contents](#contents)

## 9. Questions for the mentor

1. Is the 201-with-`FAILED`-status choice (§6.3) acceptable, or would you expect a 4xx/5xx when the engine rejects a floor?
2. Pagination is fixed at 20 runs per page with `?page=`. Worth exposing `per_page`, or fine as is?
3. Is a public, unauthenticated mesh service acceptable for the deployed demo, or should Node send a shared-secret header (§8)?

[↑ Contents](#contents)
