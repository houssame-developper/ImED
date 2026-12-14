# ImED — Image Editing PoC

**English** · [العربية](README.ar.md)

An educational proof-of-concept for a temporary image-editing service. Users register, upload
images, run edits in the background with Celery, encrypt images at rest, share them with other
accounts, and export encrypted files that another ImED user can open.

---

## Overview

ImED demonstrates a small but complete async backend:

- **Accounts** — registration, login, JWT access/refresh tokens, logout and profile management.
- **Uploads** — validated image uploads (type, size, pixel count) stored in MongoDB GridFS.
- **Transformations** — resize, crop, rotate, filter and thumbnail, executed by a Celery worker
  so HTTP requests stay fast.
- **Encryption** — AES-256-GCM encryption of the stored bytes, with the original still available
  to authorised users through a decrypt-on-read endpoint.
- **Encrypted file exchange** — download the raw ciphertext as `<name>.enc`; another logged-in user
  opens it through the UI to recover the image.
- **Sharing** — owner grants and revokes time-limited access to other users.
- **Retention** — every image expires two days after upload and is removed by an hourly purge job.
- **Protection** — per-route Redis rate limits, request-body limits and CORS.

### Project structure

```text
.
├── app/
│   ├── main.py                 # FastAPI app, UI config route and static mount
│   ├── api/                    # auth, users and images routers
│   ├── config/                 # settings and Celery configuration
│   ├── depends/                # auth and database dependencies
│   ├── middleware/             # body-size limit and rate-limit middleware
│   ├── repo/                   # MongoDB / GridFS repositories
│   ├── schemas/                # Pydantic request/response models
│   ├── service/                # auth, user, image and encryption logic
│   ├── tasks/                  # Celery tasks (transform, purge)
│   ├── utils/                  # image, encryption, password and token helpers
│   └── static/                 # multi-page Tailwind UI + ES modules
├── tests/                      # unit and integration tests
├── docker-compose.yml          # api, worker, beat, mongo, redis
├── Dockerfile
├── pyproject.toml
└── .env.example
```

---

## Architecture & Workflows

### 1. System architecture

```mermaid
flowchart LR
    subgraph Client["Browser — multi-page UI at /ui"]
        UI["HTML pages + ES modules<br/>Tailwind CSS"]
    end

    subgraph API["FastAPI API — port 8000"]
        MW["Middleware<br/>body limit · rate limit · CORS"]
        Routes["Routers<br/>/auth · /users · /images"]
        Services["Services<br/>auth · image · encryption"]
    end

    subgraph Storage["Data stores"]
        Mongo[("MongoDB<br/>users + image metadata")]
        GridFS[("GridFS<br/>image bytes")]
    end

    subgraph Background["Background processing"]
        Worker["Celery worker<br/>images.transform<br/>images.purge_expired"]
        Beat["Celery beat<br/>hourly schedule"]
    end

    Redis[("Redis<br/>DB 0 broker · DB 2 rate limit<br/>DB 3 auth state")]

    UI -->|"HTTP JSON / multipart"| MW
    MW --> Routes
    Routes --> Services
    Services -->|"metadata"| Mongo
    Services -->|"bytes"| GridFS
    Services -->|"counters / token state"| Redis
    Routes -->|"task.delay()"| Redis
    Beat -->|"schedules purge"| Redis
    Redis -->|"task messages"| Worker
    Worker -->|"read / update"| Mongo
    Worker -->|"read / update"| GridFS
```

**Step by step:**

1. **UI** — the browser loads plain HTML pages and ES modules from `/ui`. No build step is needed;
   Tailwind comes from a CDN and the API prefix is injected by `/ui/config.js`.
2. **Middleware** — every request passes through the body-size guard, the Redis rate limiter (API
   paths only) and CORS before reaching a router.
3. **Routers** — `/auth`, `/users` and `/images` validate input with Pydantic schemas and delegate
   to services; they contain no database logic of their own.
4. **Services** — enforce ownership, expiry and sharing rules, then call repositories.
5. **MongoDB** stores user accounts and image metadata (`owner_id`, `file_id`, dimensions, status,
   `encrypted`, `expires_at`).
6. **GridFS** stores the actual bytes, either plaintext or AES-GCM ciphertext.
7. **Redis DB 0** is the Celery broker; the API publishes tasks there and the worker consumes them.
8. **Redis DB 2** holds fixed-window rate-limit counters; **DB 3** holds authentication state.
9. **Celery worker** runs transforms and the retention purge in a separate process.
10. **Celery beat** publishes the hourly `images.purge_expired` schedule.

### 2. Upload and transformation workflow

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser UI
    participant A as FastAPI API
    participant R as Redis (broker)
    participant W as Celery worker
    participant M as MongoDB / GridFS

    B->>A: POST /images/upload (multipart)
    A->>A: validate type, size and pixel count
    A->>M: store bytes in GridFS + metadata (status pending)
    A-->>B: 201 ImageResponse

    B->>A: POST /images/{id}/transform (type + parameters)
    A->>A: check access and request body
    A->>R: publish images.transform.delay(id, payload)
    A-->>B: 202 ImageProcessStatus (queued, 0%)

    par Worker picks up the job
        R->>W: deliver task
        W->>M: set status processing
        W->>M: read stored bytes
        W->>W: decrypt if encrypted
        W->>W: apply Pillow transformation
        W->>W: re-encrypt if it was encrypted
        W->>M: replace bytes in place
        W->>M: set status processed (or failed + error)
    and Browser polls for progress
        loop every ~700 ms until processed / failed
            B->>A: GET /images/{id}
            A-->>B: current status
        end
    end

    B->>A: GET /images/{id}/content (or POST /decrypt)
    A-->>B: updated image bytes
    B->>B: refresh preview and show new dimensions
```

**Step by step:**

1. **Upload** — the UI sends a multipart file; the service validates the MIME type, byte size and
   pixel count, then writes the bytes to GridFS.
2. **Metadata** — a document is created with `status="pending"`, `encrypted=false` and
   `expires_at = upload + 2 days`.
3. **Queue** — `POST /images/{id}/transform` checks access first (unknown ids get 404, forbidden
   ids 403, expired ids 410) and publishes a JSON-safe payload to Redis.
4. **Immediate response** — the route returns `202 Accepted` with `status="queued"` and
   `progress=0.0`; it does not wait for the worker.
5. **Worker** — consumes the message, sets the document to `processing`, reads the bytes, decrypts
   them if needed, applies the requested edit, re-encrypts when necessary, and replaces the GridFS
   content under the same file id.
6. **Completion** — the document becomes `processed`, or `failed` with an `error` string.
7. **Polling** — the detail page asks for metadata every ~700 ms and stops at `processed` or
   `failed`, then reloads the preview. Because the file id does not change, `cache: "no-store"` is
   used so the browser does not reuse the old bytes.
8. **Result** — the UI reports the real decoded dimensions, or explains that a resize was a no-op
   because the image already fit the requested box.

### 3. Encryption and encrypted-file exchange
```mermaid
sequenceDiagram
    autonumber
    participant O as Owner (browser)
    participant A as FastAPI API
    participant M as MongoDB / GridFS
    participant F as Recipient (browser)

    O->>A: POST /images/{id}/encrypt
    A->>A: AES-256-GCM encrypt (nonce + ciphertext)
    A->>M: replace bytes, set encrypted = true
    A-->>O: 200 ImageResponse (encrypted: true)

    O->>A: GET /images/{id}/encrypted
    A->>M: read the stored ciphertext
    A-->>O: filename.enc (application/octet-stream)

    Note over O,F: the .enc file is transferred outside the app (email, USB, chat)

    F->>A: POST /images/open-encrypted (multipart .enc)
    A->>A: decrypt with the app key, verify the GCM tag
    A->>A: detect the image format from the decrypted bytes
    A-->>F: decrypted image (image/png, image/jpeg, …)
    Note over A,M: decryption happens in memory, nothing is stored
```

**Step by step:**

1. **Encrypt** — only the owner may encrypt. The service reads the stored bytes, encrypts them with
   AES-256-GCM using the app key and a fresh 12-byte nonce, and writes the result back to the same
   GridFS file.
2. **Flag** — the metadata document is marked `encrypted=true`; previews and downloads switch to the
   decrypt-on-read path.
3. **Export** — `GET /images/{id}/encrypted` returns the raw nonce + ciphertext as an attachment
   named `<filename>.enc`. This route rejects images that are not encrypted.
4. **Transfer** — the file leaves the app. Anyone with the bytes and an ImED account can attempt to
   open it.
5. **Open** — the recipient uploads the `.enc` file to `POST /images/open-encrypted` (or uses the
   **Open encrypted** page). The API decrypts with the app-wide key; GCM authentication rejects any
   modified or unrelated file with `400`.
6. **Preview** — the detected MIME type is returned with the plaintext bytes, so the browser can
   preview and download the image. Nothing is written to MongoDB or GridFS.

> **Security note:** the key is application-wide, so the `.enc` file itself is the secret. Holding
> the file is enough to open it; this is file-based sharing, not per-recipient key management.

### 4. Image lifecycle and retention

```mermaid
flowchart TD
    Up["User uploads an image"] --> Check{"Valid type,<br/>size and pixels?"}
    Check -->|"no"| Reject["422 / 413 error<br/>nothing stored"]
    Check -->|"yes"| Store["GridFS bytes + metadata<br/>status: pending<br/>expires_at = now + 2 days"]

    Store --> Transform["POST /images/{id}/transform"]
    Transform --> Queue["Task queued in Redis"]
    Queue --> Work["Worker sets status: processing"]
    Work --> Result{"Transformation<br/>succeeded?"}
    Result -->|"yes"| Done["status: processed<br/>bytes replaced in place"]
    Result -->|"no"| Failed["status: failed<br/>error recorded"]

    Done --> Access["Owner or shared user<br/>previews / downloads / encrypts"]
    Failed --> Access

    Access --> Delete{"Owner deletes<br/>the image?"}
    Delete -->|"yes"| Removed["204 No Content<br/>metadata + GridFS bytes deleted"]
    Delete -->|"no"| Expiry{"expires_at<br/>reached?"}
    Expiry -->|"no"| Access
    Expiry -->|"yes"| Purge["Hourly beat job<br/>images.purge_expired<br/>removes metadata + bytes"]
```

**Step by step:**

1. **Validation** — unsupported MIME types, oversized files and images above the pixel limit are
   rejected before storage.
2. **Storage** — accepted images get a GridFS file and a metadata document with a two-day expiry.
3. **Transform** — a queued job moves the document through `processing` to `processed` or `failed`.
4. **Access** — the owner and explicitly shared users can read, transform, encrypt and download;
   deletes, encryption and share management are owner-only.
5. **Manual delete** — the owner removes both the metadata and the GridFS bytes (`204`).
6. **Automatic expiry** — Celery beat runs `images.purge_expired` at the top of every hour and
   deletes any document whose `expires_at` has passed, including its bytes.
7. **Expired access** — expired images are hidden from listings and rejected with `410 Gone`.

---

## Tech Stack

| Layer | Technology | Role |
|---|---|---|
| API | FastAPI 0.162, Uvicorn 0.54 | HTTP routing, validation, OpenAPI docs |
| Models | Pydantic 2.14, pydantic-settings | Request/response schemas and `.env` settings |
| Database | MongoDB 7, Motor 3.7, PyMongo 4.19 | Metadata documents and GridFS byte storage |
| Queue | Celery 5.7, Redis 7 | Background transforms and scheduled purge |
| Image processing | Pillow 13 | Resize, crop, rotate, filters, thumbnails |
| Security | PyJWT 2.10, cryptography 50 | JWT auth, scrypt passwords, AES-256-GCM, HMAC |
| Frontend | HTML, Tailwind CSS (CDN), ES modules | Multi-page UI served at `/ui` |
| Tooling | uv, pytest 8.4, ruff 0.12, Docker Compose | Environment, tests, lint, local stack |

---

## Prerequisites

- **Docker** and **Docker Compose** (recommended path).
- **Python 3.12** and **uv** for the local/test workflow.
- Free ports: **8000** (API/UI), **27017** (MongoDB), **6379** (Redis).
- A modern browser with ES-module support.

---

## Installation & Setup

### 1. Create the environment file

```bash
cp .env.example .env
```

Generate the secrets (run once per value):

```bash
python -c "import os,base64;print(base64.b64encode(os.urandom(32)).decode())"
```

Put the results in `.env`:

```dotenv
JWT_SECRET_KEY=<random string>
ENCRYPTION_KEY=<base64 32-byte key>
SIGNING_KEY=<base64 32-byte key>
```

`ENCRYPTION_KEY` is required for encryption, decrypt-on-read and opening `.enc` files. Never commit
`.env`; `.gitignore` already excludes it.

### 2. Run the full stack with Docker (recommended)

```bash
docker compose up -d --build
docker compose ps
```

This starts five services:

| Service | Command | Purpose |
|---|---|---|
| `api` | `uvicorn app.main:app` | HTTP API + static UI |
| `worker` | `celery -A app.config.celery worker` | Transforms and purge tasks |
| `beat` | `celery -A app.config.celery beat` | Hourly purge schedule |
| `mongo` | `mongo:7` | Metadata + GridFS |
| `redis` | `redis:7-alpine` | Broker, rate limits, auth state |

Compose overrides the connection URLs so containers talk over the Compose network
(`mongodb://mongo:27017`, `redis://redis:6379/...`).

Open:

- UI: <http://localhost:8000/ui/>
- Interactive API docs: <http://localhost:8000/docs>

> Static UI files are baked into the image. After editing HTML/JS, rebuild the API:
> `docker compose up -d --build api`.

### 3. Run locally (optional)

```bash
uv venv
source .venv/bin/activate
uv pip install -e ".[dev]"
uvicorn app.main:app --reload
```

MongoDB and Redis must be running. In separate terminals:

```bash
celery -A app.config.celery worker --loglevel=INFO
celery -A app.config.celery beat --loglevel=INFO --schedule=/tmp/celerybeat-schedule
```

---

## Usage

### Web UI

| Page | Purpose |
|---|---|
| `login.html` / `register.html` | Sign in or create an account (password ≥ 8 characters) |
| `upload.html` | Pick or drop an image, then upload it |
| `images.html` | Gallery of owned and shared images, with status and encryption badges |
| `image.html` | Detail: preview, metadata, download, encrypt, transform, share/revoke, delete |
| `open.html` | Open a received `.enc` file and preview/download the decrypted image |

On the detail page:

- **Transform** — choose a type and fill the generated inputs:

  | Type | Parameters |
  |---|---|
  | `resize` | `width`, `height` (fit inside the box, ratio kept) |
  | `crop` | `width`, `height`, optional `x`, `y` (centred when omitted) |
  | `rotate` | `angle` in degrees (counter-clockwise, canvas expands) |
  | `filter` | `name` + optional `radius` for Gaussian blur |
  | `thumbnail` | `size` (longest side, never enlarges) |

  Supported filters: `BLUR`, `EMBOSS`, `SMOOTH`, `GAUSSIAN_BLUR`, `GRAYSCALE`.

- **Encrypt** — encrypts the stored bytes; the preview stays visible because ImED decrypts it for
  display. The page then offers **Download decrypted** and **Download encrypted**.
- **Share** — paste the recipient's user id; access can expire after N hours.
- **Delete** — permanently removes metadata and bytes.

### API quick reference

All routes are under `/api/v1`; protected routes need `Authorization: Bearer <access_token>`.

| Method | Path | Access | Purpose |
|---|---|---|---|
| POST | `/auth/register` | public | Create an account, returns tokens |
| POST | `/auth/login` | public | Exchange credentials for tokens |
| POST | `/auth/refresh` | public | Issue a new access token |
| POST | `/auth/logout` | bearer | Invalidate the current session |
| GET | `/users/me` | bearer | Current profile |
| PUT | `/users/me` | bearer | Update the account |
| DELETE | `/users/me` | bearer | Delete the account |
| POST | `/images/upload` | bearer | Upload a multipart image |
| GET | `/images` | bearer | List owned + shared images |
| POST | `/images/open-encrypted` | bearer | Decrypt an uploaded `.enc` file |
| GET | `/images/{id}` | bearer | Metadata and current status |
| GET | `/images/{id}/content` | bearer | Stored bytes |
| GET | `/images/{id}/encrypted` | bearer | Ciphertext as `<name>.enc` |
| POST | `/images/{id}/share` | owner | Grant access (optional expiry) |
| DELETE | `/images/{id}/share/{user_id}` | owner | Revoke access |
| POST | `/images/{id}/encrypt` | owner | Encrypt bytes at rest |
| POST | `/images/{id}/decrypt` | bearer | Decrypted bytes |
| POST | `/images/{id}/transform` | bearer | Queue a transform (`202`) |
| DELETE | `/images/{id}` | owner | Delete image and bytes |

### curl walkthrough

```bash
# 1. Register (or login) and keep the access token
TOKEN=$(curl -s -X POST http://localhost:8000/api/v1/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","password":"Password123!"}' | jq -r .access_token)

# 2. Upload
ID=$(curl -s -X POST http://localhost:8000/api/v1/images/upload \
  -H "Authorization: Bearer $TOKEN" \
  -F file=@photo.png | jq -r .id)

# 3. Queue a resize and poll until it finishes
curl -s -X POST http://localhost:8000/api/v1/images/$ID/transform \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"transformation_type":"resize","parameters":{"width":400,"height":300}}'
curl -s http://localhost:8000/api/v1/images/$ID -H "Authorization: Bearer $TOKEN"

# 4. Encrypt, then export the ciphertext
curl -s -X POST http://localhost:8000/api/v1/images/$ID/encrypt \
  -H "Authorization: Bearer $TOKEN"
curl -s http://localhost:8000/api/v1/images/$ID/encrypted \
  -H "Authorization: Bearer $TOKEN" -o photo.png.enc

# 5. Open the .enc file as another authenticated user
curl -s -X POST http://localhost:8000/api/v1/images/open-encrypted \
  -H "Authorization: Bearer $OTHER_TOKEN" \
  -F file=@photo.png.enc -o restored.png
```

### Tests and lint

```bash
uv run pytest
uv run ruff check .
```

### Behaviour notes

- Images expire **2 days** after upload; the hourly purge removes metadata and bytes.
- The metadata `width`, `height` and `size_bytes` fields are captured at upload time and are not
  recalculated after a transform; the detail page shows the real decoded dimensions in the result
  message and preview.
- Transformation access uses normal read access, so a user the image is shared with can also
  transform it; encrypt, delete and share management are owner-only.
