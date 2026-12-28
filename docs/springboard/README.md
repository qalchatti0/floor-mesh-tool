# Springboard capstone steps

| Step | What it asked for | File |
|---|---|---|
| 1 | Initial project idea | [Step1_Initial_Project_Ideas.md](Step1_Initial_Project_Ideas.md) |
| 2 | Project proposal | [Step2_Project_Proposal.md](Step2_Project_Proposal.md) |
| 3 | Front-end screens and control flow | [Step3_Frontend_Flow.html](Step3_Frontend_Flow.html) |
| 4 | Database model | [Step4_Database_Model.md](Step4_Database_Model.md) ([html](Step4_Database_Model.html)) |
| 5 | API plan | [Step5_API_Plan.md](Step5_API_Plan.md) |
| 6 | Build, test, deploy, document | the repo itself — see the [main README](../../README.md) |

## Step 6 checklist

| Step 6 item | Where it is |
|---|---|
| Project structure | one repo, three services: `frontend/`, `backend/`, `mesh-service/` |
| CRUD against the database | `backend/src/models`, `backend/src/controllers` — PostgreSQL (see note) |
| REST API | `backend/src/routes/index.js`, documented in Step 5 |
| Authentication and authorization | bcrypt + JWT in an httpOnly cookie; every query is scoped to the owner, other users' data answers 404 |
| React UI and layout | `frontend/src/pages`, `frontend/src/components` |
| UI wired to the API | `frontend/src/lib/api.js` |
| State management | React Context (`frontend/src/context`) |
| CSS | `frontend/src/index.css` |
| Unit and integration tests | Jest + Supertest (backend), pytest (engine), Vitest (frontend) — `run_all_tests.bat` |
| Deploy | `render.yaml` (Render Blueprint) |
| Documentation | main README, this folder |

**Note on the stack.** The Step 6 brief suggests Next.js and MongoDB. This project uses
React (Vite) + Express + PostgreSQL + a Python meshing service, the stack approved with
the mentor at Step 2. PostgreSQL was chosen because the data is a strict relational
tree (user → project → floor → mesh run → nodes and elements) with foreign keys that
stop a mesh element citing a node from another run; see the Step 4 model.
