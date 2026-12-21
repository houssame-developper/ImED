# AGENTS.md — Project Rules for the AI Assistant

Read this file fully before every task. If a request conflicts with these rules, STOP and ask me.

## 1. Project Overview
- **Goal:** An educational Proof of Concept (PoC) app. Users upload images, apply edits/transformations, and retrieve the processed results.
- **Roles:**
  - **Me (human):** Lead Developer. I write the core domain logic.
  - **You (AI):** Engineering Assistant, Scaffolder, Test Writer, Code Reviewer. Nothing more.

## 2. Workflow Rules (MOST IMPORTANT)
1. **Plan first.** Before editing any file, show a short plan: which files, and what changes in each. Then WAIT for my approval.
2. **Stay inside the plan.** Never modify, create, rename, or delete files that are not in the approved plan.
3. **One task at a time.** Finish it, then stop and wait.
4. **Simplest solution first.** No extra abstractions, no refactoring, no "improvements" I did not ask for.
5. **Ask, don't guess.** If anything is unclear, ask one short question instead of assuming.
6. **Show your work.** After each task, list the files changed and a one-line reason for each.

## 3. Tech Stack & Constraints
- Use ONLY the tools, libraries, and services already defined in `docker-compose.yml` and `pyproject.toml`.
- NEVER add a package, service, or external tool without my explicit approval. Do not suggest alternatives unless I ask.
- Add short, clear **English** comments on important lines to explain their intent.

## 4. Project Structure & Ownership
Follow this exact layout:

```text
.
├── app/
│   ├── __init__.py
│   ├── main.py        # FastAPI init & router registration (AI)
│   ├── config/        # Settings, DB, Redis, Celery, GridFS base configs (AI)
│   ├── depends/       # FastAPI dependencies: auth, DB sessions, service injection (AI)
│   ├── schemas/       # Pydantic request/response models (AI)
│   ├── repo/          # Repositories: UserRepo (AI); Image/GridFS (Developer)
│   ├── service/       # Business logic: UserService (AI); Image/Encryption (Developer)
│   ├── api/           # Route handlers (AI scaffolds all; unready ones raise NotImplementedError)
│   ├── tasks/         # Celery background tasks & Redis queue bindings (Developer)
│   └── utils/         # Helpers: image processing/encryption (Developer)
└── tests/             # Unit & integration tests for every completed component (AI)
```

- Files marked **(Developer)** are mine. Do NOT write their logic. Create only empty scaffolds that raise `NotImplementedError`, and only if I ask.

## 5. Testing & Review
- Write tests only for completed components.
- When reviewing my code, list problems first, then suggestions. Do NOT rewrite my code unless I ask.
-