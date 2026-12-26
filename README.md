# Musix — AI voice & background-music splitter

Musix is a self-hosted web app that separates the voice/vocals from the background music in one audio recording. Upload an **MP3, WAV, or M4A** file and download exactly two finished, synchronized MP3s:

- `<name>-voice.mp3` — speech and vocals, isolated from the music
- `<name>-bg.mp3` — instrumental/backing music, with the voice separated out

`<name>` is the uploaded file's name without its extension (for example, `tone.wav` gives `tone-voice.mp3` and `tone-bg.mp3`).

Separation uses the pretrained **Demucs `htdemucs`** model (real waveform-domain neural source separation, not filtering/EQ). Heavy work runs in a server-side worker; the browser only uploads, polls, previews, and plays results.

> AI separation is never perfect. Faint bleed and artifacts can remain, especially with loud music under quiet speech, heavy reverb, or unusual material. The UI sets expectations and both resulting players are independent so each stem can be auditioned separately.

---

## Quick start

### Prerequisites

- Docker Engine with Compose v2 (`docker compose`)
- Network access for the **first image build** (PyTorch wheels + Demucs weights are baked into the worker image; runtime separation needs no internet)
- Recommended: 4 GB+ available RAM and 5 GB+ free disk for images, with extra room for jobs. A GPU is optional (CPU is the default).

Node, Python, FFmpeg, and Demucs are **not** needed on the host when using Docker Compose.

### Run the stack

```bash
cp .env.example .env                 # optional: review defaults first
docker compose up -d --build         # or `make up` if make is installed
```

Then open **http://127.0.0.1:8080**.

```bash
docker compose ps
curl http://127.0.0.1:8080/api/health
docker compose logs -f api worker web
docker compose down                  # stop; keeps the data volume
docker compose --profile test down -v --remove-orphans  # stop AND delete data volume (downloads gone)
```

`make` is **not required**; the `Makefile` is an optional shortcut wrapper (`make up`, `make down`, `make logs`, `make test`, `make test-real`, `make clean`) for the Compose commands above. `make clean` is equivalent to the volume-deleting `down -v` command.

Default exposure is `127.0.0.1:8080`. To listen on another interface/port, set in `.env`:

```dotenv
MUSIX_BIND_ADDRESS=0.0.0.0
MUSIX_WEB_PORT=8080
```

There is **no built-in user authentication or TLS**. If you bind beyond localhost, put Musix behind an authenticated HTTPS reverse proxy/firewall.

### Deploy to Render.com

The repository includes a Render Blueprint (`render.yaml`) and a root `Dockerfile` for a single-service deployment.

Render persistent disks attach to **one service only** and cannot be shared between a web service and a background worker. Because Musix keeps its SQLite queue and audio files together under `MUSIX_DATA_DIR` (`/data`), the Render image runs the API, the single Demucs worker, and the built React UI in one container. In this mode FastAPI serves the SPA directly (with the same security headers as the Nginx config) and the entrypoint binds to `0.0.0.0:$PORT`; the local Compose stack with Nginx + separate api/worker containers is unchanged.

1. Push this repository to GitHub, GitLab, or Bitbucket.
2. In the Render Dashboard, choose **New → Blueprint** and select the repository. Render reads `render.yaml` and creates the `musix` web service with a 10 GB persistent disk mounted at `/data`.
3. Review the plan/region if desired and deploy. The Blueprint defaults to `2c-4g` in `oregon`; keep `numInstances: 1` because the worker and SQLite queue are intentionally single-writer.
4. Open `https://<service-name>.onrender.com` once the health check at `/api/health` passes.

Manual setup without the Blueprint is equivalent to creating a **Web Service** with runtime **Docker**, Dockerfile path `./Dockerfile`, build context `.`, health check path `/api/health`, a persistent disk mounted at `/data` (10 GB), and the environment variables from `render.yaml`. Do not split the API and worker into separate Render services—they cannot share the disk.

Render-specific notes:

- **Paid instance + disk required.** Render's free web service has no persistent disk and only 512 MB RAM, which is not enough for PyTorch/Demucs. Use the default `2c-4g` plan for headroom (4 GB+ RAM is recommended for full-length uploads), or lower it only for short clips.
- **First build is slow and large.** The image installs CPU PyTorch and bakes the `htdemucs` weights during the Render build; later layers/builds are cached. Runtime separation needs no internet access.
- **Deploys/restarts interrupt active work.** Attaching a disk disables zero-downtime deploys, so Render stops the old instance before starting the new one. Queued jobs persist on the disk; a job mid-separation is marked failed with retryable `WORKER_INTERRUPTED` on the next worker startup.
- **Public URL, no auth.** Render provides HTTPS for the `onrender.com` domain, but Musix still has no built-in user authentication. Anyone with the URL can upload audio while the instance is running.

### Run on an NVIDIA GPU (optional)

The CPU path is the tested default. The GPU override uses an NVIDIA device reservation and builds PyTorch from the CUDA wheel index:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
```

Requirements: NVIDIA driver + NVIDIA Container Toolkit, and a CUDA wheel compatible with your driver. The override defaults to `TORCH_INDEX_URL=https://download.pytorch.org/whl/cu121` (PyTorch 2.5.1 CUDA 12.1); override `TORCH_INDEX_URL` in `.env` if you need a different PyTorch 2.5.1 wheel index. The GPU configuration was **not executed** on the CPU-only development host used for verification; CPU separation and tests are verified.

---

## Using the app

The UI implements five clear states:

1. **Empty upload** — drop zone or file picker, accepted formats, configured size and duration limits, and inline validation for unsupported, empty, oversized, or unreadable files.
2. **File ready** — sanitized filename, duration, size, type, local preview player with play/pause/seek/volume, MP3 bitrate selector (default **192 kbps**), and an optional **Normalize volume** switch (default off). Client-side checks give fast feedback; the server repeats every check authoritatively.
3. **Processing** — upload progress via XHR, then live queued/preparing/separating/encoding/validating stages, percentage progress, elapsed time, and a reconnectable warning if a status poll loses the network.
4. **Completed** — exactly two stem cards, each with its own independent audio player (play, pause, seek, volume slider, mute) and download link, plus remaining retention time.
5. **Error** — a safe message with a reference code, **Try again** / **Reconnect** for retryable failures, and **Choose another file**. Non-retryable failures hide retry; a configuration load failure offers **Reload**.

Audio players are native HTML `<audio>` elements; seeking uses HTTP Range requests. Nothing is sent to third parties (the page loads only same-origin assets).

---

## Architecture

```
Browser (React + Vite build)
        │  HTTPS/HTTP
        ▼
  web — Nginx unprivileged
  static SPA + /api reverse proxy + security headers
        │  /api
        ▼
  api — FastAPI (no ML runtime)
  upload validation → SQLite queue → status / downloads
        │                         ▲
        │ shared /data volume    │ durable job state
        ▼                         │
  worker — single process, Demucs + FFmpeg
  claim FIFO job → separate → encode → validate → publish
```

- **web** (`frontend/`): React 19 + Vite app built in a multi-stage Dockerfile and served by `nginxinc/nginx-unprivileged:1.27-alpine`. Nginx proxies `/api/` with request streaming, passes Range requests/responses, adds CSP and other security headers, hides duplicate upstream headers, and returns the same safe JSON error shape on upstream failures (`502/503/504`) and Nginx body-limit `413`.
- **api** (`backend/app/api.py`, `main.py`): FastAPI streaming upload handling, extension/container/format/duration/smoke-decode checks, durable SQLite queue, job polling, download serving, explicit deletion, expiry-on-read, and structured safe errors.
- **worker** (`backend/app/worker.py`, `pipeline.py`): one process claims jobs atomically from SQLite, runs the full separation pipeline in isolated work directories, enforces deadlines/process-group cleanup, recovers interrupted jobs at startup, and periodically sweeps expired data.
- **Storage** (`/data` named volume shared by api + worker): SQLite database, uploads, work directories, temporary files, and published outputs. All relative paths are derived from `MUSIX_DATA_DIR`.

### Separation pipeline

The pipeline in `backend/app/pipeline.py` is fully implemented; there is no placeholder separation:

1. **Validate (API)** — filename is reduced to a display-only basename (no paths/control chars, bounded length). Extension must be `.mp3`, `.wav`, or `.m4a`; the file is streamed to disk with a hard size limit; `ffprobe` verifies it has real audio, and the actual container must match the extension (so a WAV renamed `.mp3` is rejected). Container duration must be within the configured range; a short FFmpeg smoke decode catches corrupt payloads.
2. **Prepare (worker)** — FFmpeg decodes any accepted input (MP3/WAV/M4A) to a 44.1 kHz stereo PCM WAV (16-bit signed WAV / float handling as required by the pipeline) for Demucs.
3. **Separate** — runs `python -m demucs -n htdemucs --two-stems vocals --float32` on the server. The model produces `vocals` (voice/vocals) and `no_vocals` (all remaining accompaniment/music). Model output is never clipped or frequency-masked by us.
4. **Encode** — FFmpeg with `libmp3lame` creates both MP3s at the requested constant bitrate (128/192/256/320 kbps exposed by default; 192 default). The pipeline trims/pads both stems to the exact prepared duration so they stay aligned, deletes container metadata/chapters, restores the source sample rate when MP3 supports it (`8/11.025/12/16/22.05/24/32/44.1/48 kHz`; otherwise 48 kHz, never above source), and writes both outputs from the same timing base.
   - **Optional normalization** measures integrated loudness + true peak and applies **one linear gain** (`volume=...dB`) only: no compressor, limiter, EQ, or dynamic processing. Gain is capped by the peak ceiling and maximum gain setting, and skipped for near-silent stems.
5. **Validate and publish atomically** — both MP3s must pass format/container/codec/sample-rate/channel/bitrate checks, duration tolerance against both the prepared input and each other, and a full FFmpeg decode. Only after both pass are they published into `/data/outputs/<job_id>/` with exact names `voice_only.mp3` and `background_music_only.mp3`, and the job is marked completed. If anything fails, both published outputs are removed and the job fails safely.
6. **Cleanup** — source, work, and stem files are removed on success or failure. Only the two MP3s remain for the retention window (see below).

Job failures use stable safe error codes (e.g. `CORRUPT_AUDIO`, `PROCESSING_TIMEOUT`, `INSUFFICIENT_RESOURCES`, `SEPARATION_FAILED`, `ENCODING_FAILED`, `OUTPUT_VALIDATION_FAILED`, `WORKER_INTERRUPTED`). Internal paths, stderr, and tracebacks are logged server-side and never returned to the client.

### Queue and durability

- SQLite (`/data/musix.sqlite3`) is the durable queue shared by API and worker; jobs are claimed FIFO in a transaction, and capacity counts queued + processing jobs (`MUSIX_MAX_QUEUE_SIZE`, default 8).
- The worker is intentionally single-instance/single-process so one CPU-heavy Demucs job runs at a time; additional uploads wait in the queue.
- On worker startup: any job left `processing` from a crash/kill is marked failed with safe retryable `WORKER_INTERRUPTED`, work directories are cleared, orphaned uploads/outputs are cleaned, and queued jobs remain and are processed.
- Timeouts are a **whole-job deadline** (`MUSIX_PROCESSING_TIMEOUT_SECONDS`, default 1800 s) enforced for Demucs and FFmpeg; on expiry the process group is killed and the job fails with `PROCESSING_TIMEOUT`. OOM kills and resource failures map to safe retryable/resource codes.
- Before heavy work, the worker estimates required disk (prepared WAV + both float32 stems + MP3s, ×1.15 plus 64 MiB headroom) and refuses new work if free space cannot cover the estimate and `MUSIX_MIN_FREE_DISK_MB`.
- `POST /api/jobs` returns `503` with `Retry-After` when the queue is at capacity.

### Retention and cleanup policy

| Item | Policy |
|---|---|
| Source upload, work dir, Demucs stems | Deleted as soon as the job finishes successfully or fails. |
| Published outputs (`voice_only.mp3`, `background_music_only.mp3`) | Kept until `MUSIX_RETENTION_MINUTES` after completion (default **60 min**). After that they are deleted. |
| Successful job files | Also deleted immediately via `DELETE /api/jobs/{id}` when the job is completed (or failed). |
| Deleted/expired job row | Replaced by a metadata-wiped **tombstone**: filename, format, size, duration, timestamps/outputs are cleared; only `status=expired` and a safe `JOB_EXPIRED` error remain. Downloads return `410`. |
| Failed job | No outputs remain; safe error record is kept until the same retention expiry, then wiped to a tombstone. |
| Queued jobs | Persist across restarts and are processed when a worker is available; deleting a queued/processing job is refused with `409`. |
| Orphaned uploads / temp files | Cleaned on worker startup (upload dirs without a job row after `max(MUSIX_UPLOAD_TTL_MINUTES, 5 min)`; dirs for terminal jobs immediately) and stale `/data/tmp` entries older than `MUSIX_UPLOAD_TTL_MINUTES` are removed by periodic sweeps. |

Expiry is enforced by a sweep (`MUSIX_SWEEPER_INTERVAL_SECONDS`, default 30 s) that runs between jobs in the single worker, and lazily when a job is read or a download is requested past its expiry, so deadlines are still enforced while a long job runs. Data is not backed up; `make clean` removes the named volume and all outputs/tombstones.

---

## API

All API routes are under `/api`; JSON fields use camelCase. Errors always use:

```json
{"error": {"code": "SAFE_CODE", "message": "User-safe message", "retryable": true}}
```

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Liveness `{"status":"ok"}` |
| `GET` | `/api/config` | Public limits/defaults: formats, 50 MB max, 1–600 s, bitrates, defaults, retention, queue size |
| `POST` | `/api/jobs` | Multipart upload: `file` (required), `bitrate_kbps` (optional, default 192), `normalize` (optional boolean, default false). Returns `202` with the queued job. |
| `GET` | `/api/jobs/{job_id}` | Current job state, stage, progress, safe error, retention timestamps, and (when completed) exactly two outputs. Expired jobs return a metadata-cleared tombstone. |
| `GET` | `/api/jobs/{job_id}/download/{kind}` | `kind` is `voice` or `music`. Serves the MP3 inline with Range support; add `?download=true` for `Content-Disposition: attachment`. Unknown/missing job `404`; not ready `409`; expired/deleted `410`. |
| `DELETE` | `/api/jobs/{job_id}` | Delete a finished (completed/failed) job's files and wipe metadata; returns `204`. Queued/processing jobs return `409`. |

Example session:

```bash
# Upload (default 192 kbps, normalization off)
curl -sS -F "file=@recording.mp3" http://127.0.0.1:8080/api/jobs

# With options
curl -sS -F "file=@recording.m4a" -F "bitrate_kbps=256" -F "normalize=true" \
  http://127.0.0.1:8080/api/jobs

# Poll until status == "completed"
curl -sS http://127.0.0.1:8080/api/jobs/<job_id>

# Download both synchronized MP3s
curl -OJ "http://127.0.0.1:8080/api/jobs/<job_id>/download/voice?download=true"
curl -OJ "http://127.0.0.1:8080/api/jobs/<job_id>/download/music?download=true"

# Remove files immediately
curl -X DELETE -i http://127.0.0.1:8080/api/jobs/<job_id>
```

The UI treats job IDs as opaque hex; malformed IDs return structured `404 JOB_NOT_FOUND` without touching the filesystem. `GET /api/jobs/{id}` exposes only: `id, status, stage, progress, filename, durationSeconds, sampleRate, bitrateKbps, normalize, createdAt, completedAt, expiresAt, error, outputs`. Output URLs are relative `/api/jobs/<id>/download/<kind>` paths; no internal filesystem path is ever serialized.

---

## Configuration

All backend settings use the `MUSIX_` prefix and are read by both api and worker so they agree. Compose passes them from `.env`; `.env.example` documents the defaults.

| Variable | Default | Meaning / constraints |
|---|---|---|
| `MUSIX_BIND_ADDRESS` | `127.0.0.1` | Host interface for published web port (Compose interpolation only). |
| `MUSIX_WEB_PORT` | `8080` | Host port mapped to Nginx's container port 8080. |
| `MUSIX_MAX_FILE_SIZE_MB` | `50` | Upload limit (1–2048 MB), enforced while streaming and by `Content-Length` pre-check. If raising above ~60 MB, also raise `client_max_body_size` in `frontend/nginx.conf` (64m default allows 50 MB + multipart overhead). |
| `MUSIX_MIN_DURATION_SECONDS` | `1` | Minimum audio duration. |
| `MUSIX_MAX_DURATION_SECONDS` | `600` | Maximum audio duration (10 min). Note: a 10-min 44.1 kHz stereo 16-bit WAV exceeds the 50 MB default; MP3/M4A fit, or raise the size limit + Nginx body limit. |
| `MUSIX_MAX_QUEUE_SIZE` | `8` | Active capacity (queued + processing), 1–100. |
| `MUSIX_PROCESSING_TIMEOUT_SECONDS` | `1800` | Whole-job hard deadline, 10–86400 s. |
| `MUSIX_RETENTION_MINUTES` | `60` | Output retention after completion/failure (1–10080). |
| `MUSIX_UPLOAD_TTL_MINUTES` | `60` | Age threshold for stale temp entries and orphaned upload directories (5–1440). |
| `MUSIX_SWEEPER_INTERVAL_SECONDS` | `30` | Retention/temp sweep cadence in worker. |
| `MUSIX_WORKER_POLL_INTERVAL_SECONDS` | `1` | Idle worker poll interval. |
| `MUSIX_MIN_FREE_DISK_MB` | `512` | Refuse work when free disk is below this (64+). |
| `MUSIX_MP3_BITRATE_DEFAULT` | `192` | Default bitrate; must be in allowed list. |
| `MUSIX_ALLOWED_BITRATES` | `128,192,256,320` | Comma-separated subset of `64,96,128,160,192,224,256,320`. |
| `MUSIX_NORMALIZE_TARGET_LUFS` | `-16` | Optional normalization target (−40 to −5 LUFS). |
| `MUSIX_NORMALIZE_PEAK_DB` | `-1` | True-peak gain ceiling (dBTP, −10 to 0). |
| `MUSIX_NORMALIZE_MAX_GAIN_DB` | `12` | Maximum linear gain (0–40 dB). |
| `MUSIX_NORMALIZE_SILENCE_THRESHOLD_LUFS` | `-60` | Stems at/below this loudness are treated as silent and not gained. |
| `MUSIX_DEMUCS_MODEL` | `htdemucs` | Demucs model name (image bakes `htdemucs`; custom models need build-time download). |
| `MUSIX_DEMUCS_DEVICE` | `auto` | `auto`, `cpu`, `cuda`, or `mps`. Compose defaults it to `cpu`; the GPU override sets `cuda` for the worker. |
| `MUSIX_LOG_LEVEL` | `INFO` | Worker log level. |
| `TORCH_INDEX_URL` | CPU index | Build arg selecting PyTorch/torchaudio wheels; GPU override uses `https://download.pytorch.org/whl/cu121`. |

Frontend dev server: `VITE_API_PROXY` overrides the Vite `/api` proxy target (default `http://localhost:8080`).

Render.com additionally uses `PORT` (injected by Render, default `10000`) and `MUSIX_STATIC_DIR` (set to `/app/frontend_dist` in the root `Dockerfile` so FastAPI serves the built SPA). Compose does not set `MUSIX_STATIC_DIR`; Nginx continues to serve the frontend there.

---

## Local development (without Compose)

Docker Compose is the supported/tested path because Demucs + PyTorch + FFmpeg are heavy native dependencies. For code iteration:

```bash
# Frontend (Node 24+; needs a running API at :8080 or set VITE_API_PROXY)
cd frontend
npm ci
npm run dev          # http://localhost:5173, proxies /api to localhost:8080
npm test             # Vitest + React Testing Library (jsdom)
npm run build
```

Backend (Python 3.11 + FFmpeg/ffprobe on PATH):

```bash
cd backend
python3.11 -m venv .venv && . .venv/bin/activate
pip install -r requirements-api.txt -r requirements-dev.txt
export MUSIX_DATA_DIR="$PWD/.data"
uvicorn app.main:app --host 127.0.0.1 --port 8000
# In another shell, same venv + data dir, install worker deps and run the worker:
pip install --index-url https://download.pytorch.org/whl/cpu "torch==2.5.1" "torchaudio==2.5.1"
pip install -r requirements-worker.txt
MUSIX_DATA_DIR="$PWD/.data" python -m app.worker
```

Host prerequisites: Python 3.11, FFmpeg/ffprobe (for `flite`-generated speech tests, build with libflite), and PyTorch 2.5.1 + torchaudio 2.5.1 matching the index. `soundfile==0.13.1` is pinned in `requirements-worker.txt` because Demucs saves stems through `torchaudio.save`, and torchaudio 2.5.x needs an audio backend such as soundfile's bundled libsndfile. `requirements-api.txt` stays lightweight (no ML runtime).

Pinned runtime: FastAPI 0.115.6, uvicorn 0.34.0, python-multipart 0.0.20, pydantic-settings 2.7.1; Demucs 4.0.1, torch/torchaudio 2.5.1, soundfile 0.13.1. Frontend: React 19.3.1, Vite 8.4.4, Vitest 5.1.2, Testing Library, jsdom. Images: Python 3.11-slim, Node 24-alpine build, nginxinc/nginx-unprivileged 1.27-alpine runtime.

---

## Testing

Three test layers are included in the repository, plus browser/API end-to-end verification that was run against the Compose stack.

### 1. Fast backend tests (no ML model; ~18 s)

```bash
# direct Compose command (no make needed):
docker compose --profile test build api-test
docker compose --profile test run --rm api-test
# or, if make is installed: make test-backend
```

`api-test` is the lightweight API image with `requirements-dev.txt`. Result on this project: **70 passed, 4 real tests deselected**. A fake separator copies FFmpeg-generated WAV stems through the real FFmpeg MP3 encode/validation/publish/cleanup pipeline. These tests verify:

- Upload validation: accepted MP3/WAV/M4A, uppercase extensions, server defaults (192 kbps, normalize off), filename sanitization/bounds, empty files, oversized uploads, unsupported extensions, corrupt/random bytes, container-vs-extension mismatch, short/long durations, invalid options.
- Queue/database: FIFO claim, capacity counting, queue-full `503` + `Retry-After`, job state transitions, invalid IDs, explicit DELETE rules.
- Pipeline: exactly two valid MP3s, 48 kHz restoration and requested bitrate, normalization is linear/peak-safe, fake/real FFmpeg failure cleanup, corrupt source failure, timeout enforcement, OOM detection, insufficient disk rejection, invalid encoder output rejection.
- API: structured errors, exactly two outputs/downloads, `409` before ready, `404` unknown jobs/outputs, `410` expired/missing files, deletion cleanup, expiry-on-read, policy-expiry sweep, stale temp cleanup, worker startup recovery/orphans.

### 2. Frontend tests (~5 s)

```bash
cd frontend && npm ci && npm test
# or, if make is installed: make test-frontend
```

Result: **23 passed** across 3 Vitest files. Covers upload-format/size/duration helpers; all five UI states (empty, ready/preview/options, uploading/processing, completed with exactly two independent players/downloads, error); retryable upload retry with the same file/options; failed job retry; non-retryable error; poll connection loss/reconnect; config load error/reload; malformed completed response; and player play/pause/seek/volume/mute/error/source-change isolation.

### 3. Real Demucs integration tests (~2 min on CPU)

```bash
docker compose --profile test build worker-test
docker compose --profile test run --rm worker-test
# or, if make is installed: make test-real
```

`worker-test` contains the real pinned CPU PyTorch + Demucs 4.0.1 + preloaded `htdemucs` model + NumPy. Result: **4 passed** (≈2 min on the CPU-only development host; final run 109 s). Fixtures are generated deterministically at test time (FFmpeg `flite` speech + procedural NumPy instrumental music), plus one checked-in 73 KB CC0 a-cappella excerpt (`backend/tests/fixtures/singing_twinkle_cc0.ogg`, details in `backend/tests/fixtures/README.md`):

- `test_real_mixed_speech_and_music` — mixed speech + instrumental through full real pipeline, validates both MP3s/sync and separation quality.
- `test_real_singing_and_instrumental_restores_48khz` — real singing excerpt + instrumental encoded as 48 kHz WAV, bitrate 256, normalization on; verifies both MP3s are restored to 48 kHz and separated.
- `test_real_short_and_single_source_recordings` — short voice-only (speech) and short music-only inputs; verifies each produces two valid MP3s and that energy/correlation lands overwhelmingly in the expected stem.
- `test_real_long_recording_keeps_timing_and_separation` — ~24 s mixed recording spanning multiple Demucs chunks; verifies timing alignment and separation quality across the whole file.

Quality assertions are deliberately looser than observed output (to avoid hardware/BLAS flakiness): target correlation ≥ 0.80, SI-SDR ≥ 6 dB (8 dB for single-source stems), cross-source correlation ≤ 0.35, alignment error ≤ 30 ms. Observed on this host through the **full real pipeline including MP3 encode**:

| Case | Target correlation | SI-SDR | Cross-source correlation | Alignment lag |
|---|---|---|---|---|
| 8 s speech + synthetic instrumental | 0.990 (voice), 0.986 (music) | 16.72 dB / 15.71 dB | 0.017 / 0.021 | 0.0 ms |
| 8 s real singing + synthetic instrumental | 0.996 (voice), 0.993 (music) | 20.97 dB / 17.97 dB | 0.014 / 0.013 | 0.0 ms |

These numbers are against known synthetic instrumental stems and a CC0 singing clip; they are a sanity/quality gate, not a claim of state-of-the-art separation on arbitrary commercial recordings. For a 22 s 44.1 kHz input, independent decode counted **970,200 frames (22.0000 s)** in the input and in **both** output MP3s.

### 4. End-to-end verification performed against the running Compose stack

Using `docker compose up -d --build` and external curl/Python + Playwright/Chrome checks:

- **Formats/inputs:** uploaded an MP3, M4A, and WAV through Nginx/API; verified 202 → queued → preparing → separating → encoding → validating → done, exactly two outputs named `voice_only.mp3` / `background_music_only.mp3`, sizes, MP3 probe fields, full decode, and Range `206` responses. Tested 7.97 s speech+music, 8 s singing+instrumentation (256 kbps, normalize), 22 s long mixed WAV (128 kbps), 1.5 s short voice, 4 s short music-only, and 320 kbps output.
- **Rejections (real stack):** unsupported `.txt` → `415 UNSUPPORTED_FORMAT`, empty `.wav` → `400 EMPTY_FILE`, random `.mp3` → `422 CORRUPT_AUDIO`, WAV disguised as `.mp3` → `415 UNSUPPORTED_FORMAT`, 51 MB WAV → `413 FILE_TOO_LARGE`, 0.3 s WAV → `422 DURATION_TOO_SHORT`, 601 s WAV → `422 DURATION_TOO_LONG`, invalid bitrate → `422 INVALID_OPTIONS`. Verified responses contain no `/data`, tracebacks, or FFmpeg/Demucs internal error text.
- **Failure/resilience:** stopped the API container → Nginx returned its safe JSON `503 SERVICE_UNAVAILABLE`; started API → health recovered. In the browser, simulated an upload `503 SERVICE_BUSY` → error state with reference code and **Try again**; retry completed with a new job. Also verified the UI handles queue/network polling failures via the frontend tests.
- **Browser UI (Playwright/Chrome 158):** empty state; client-side unsupported/empty inline alerts (no POST); ready state with blob preview, metadata, bitrate 256 + normalize toggle; uploading state via delayed POST; processing state with live progress; completed state with exactly two players and downloads; independent play/pause; seeking voice to 3 s leaves music unchanged; voice volume/mute leaves music untouched; real browser downloads via both links; mobile (390×844) no horizontal overflow on empty/completed states; start-over; error state + retry; checked console had no unexpected errors/page errors. Screenshots are in the scratch workspace only, not part of the deliverable.
- **Cleanup/expiry (separate Compose project):** retention set to 1 min, sweeper 2 s; after completion outputs existed; after 65 s the job read returned `status=expired` with filename/duration cleared, outputs empty, `JOB_EXPIRED`; both downloads returned `410`; `/data/outputs`, `/data/uploads`, `/data/work` had zero entries. Explicit `DELETE` returned `204`, then tombstone GET + `410` download; deleting active jobs refused with `409` (backend tests).
- **Performance observed (CPU-only host, end-to-end worker job log):**

  | Input | Duration | Options | Worker elapsed |
  |---|---|---|---|
  | Mixed speech + instrumental MP3 | 7.97 s | 192 kbps | 18.7 s |
  | Singing + instrumental M4A | 8.00 s | 256 kbps, normalize | 18.6 s |
  | Long mixed WAV | 22.00 s | 128 kbps | 26.4 s |
  | Short voice WAV | 1.50 s | 192 kbps | 12.7 s |
  | Short music-only WAV | 4.00 s | 320 kbps | 14.4 s |

  Short files still take ~12 s because each job loads the model and Demucs pads to its processing window. Timings vary with CPU cores, RAM bandwidth, model choice, and input length.

### Manual/repeatable checks

If you want to reproduce the browser flow without a test script: run `make up`, open http://127.0.0.1:8080, and try valid files from each class plus the rejection cases above. The API examples in the API section can be used for scripted checks. To repeat the retention check quickly:

```bash
MUSIX_WEB_PORT=8089 MUSIX_RETENTION_MINUTES=1 MUSIX_SWEEPER_INTERVAL_SECONDS=2 \
  docker compose -p musix-expiry up -d --no-build
# upload, wait for completion, wait >60 s, check GET /api/jobs/<id> and download 410
docker compose -p musix-expiry down -v
```

---

## Security, privacy, and limits

- **No path leakage:** errors are constructed from a fixed safe catalog; FastAPI validation errors are normalized; unexpected exceptions return generic structured errors. Request validation, filenames, and internal paths are sanitized. Tests assert no `/data`, tracebacks, or stderr appear in API or UI errors.
- **Input isolation:** uploads use generated hex job IDs as directories; only sanitized display filenames are stored; output download `kind` is allow-listed to `voice`/`music`; job IDs must match 32 lowercase hex chars.
- **Resource protection:** bounded upload size (checked via Content-Length and streamed count), Nginx body limit, duration limits, queue cap with `Retry-After`, free-disk check, whole-job deadline, process-group kill on timeout/shutdown, temporary directory cleanup, and retention sweeps.
- **Browser hardening:** CSP `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'` (inline styles are needed only for CSS progress/variable widths; no inline scripts, no third-party origins); `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; Nginx `server_tokens off`; duplicate upstream security headers hidden. Containers run as non-root users (`musix` UID 10001, nginx unprivileged UID 101), with `no-new-privileges:true`.
- **MP3 metadata:** output files are encoded with container metadata/chapters removed (`-map_metadata -1 -map_chapters -1`), so they don't carry through source tags.
- **Privacy:** no telemetry, analytics, third-party fonts, or external API calls; previews use local blob URLs; uploaded audio is sent only to your own API.
- **Limitations:** htdemucs is trained mainly for music vocal/accompaniment separation. Speech over music, whispered or very reverberant speech, strong accents, children's voices, multiple simultaneous speakers, and unusual instruments can show bleed or artifacts. Singing with vibrato or choral texture can partly land in the accompaniment stem; an instrumental stem contains everything that isn't vocals (including sound effects or non-vocal instruments). Output is MP3 (lossy) at the chosen bitrate. There is no persistent user library or authentication; outputs expire. The default 50 MB limit is the binding constraint for uncompressed long WAV files. GPU acceleration requires a working NVIDIA setup and was not exercised on this host. The queue is intentionally single-worker; run separate deployments/workers per instance rather than scaling one SQLite volume horizontally.

---

## Project layout

```
.
├── Dockerfile                  # Render.com combined api + worker + SPA image
├── render.yaml                 # Render Blueprint (one web service + persistent disk)
├── docker-compose.yml          # web + api + worker + test profiles
├── docker-compose.gpu.yml      # optional NVIDIA worker override
├── .env.example                # every Compose-exposed setting + defaults
├── Makefile                    # up/down/logs/test/test-real/test-frontend/clean
├── backend/
│   ├── Dockerfile              # api, api-test, worker, worker-test targets
│   ├── requirements-api.txt    # FastAPI/uvicorn stack (no torch)
│   ├── requirements-worker.txt # Demucs + soundfile
│   ├── requirements-dev.txt    # pytest, httpx, timeout
│   ├── pytest.ini              # markers: real
│   ├── app/
│   │   ├── main.py             # app factory/entry
│   │   ├── api.py              # routes, upload streaming, download, errors
│   │   ├── frontend.py         # optional SPA hosting for single-container Render mode
│   │   ├── render.py           # Render entrypoint: API + worker in one service
│   │   ├── audio.py            # ffprobe + container/format helpers
│   │   ├── validation.py       # filename + upload validation
│   │   ├── schemas.py          # camelCase API models
│   │   ├── config.py           # MUSIX_* settings
│   │   ├── db.py               # SQLite job store (FIFO/capacity/expiry)
│   │   ├── cleanup.py          # retention, artifacts, startup cleanup
│   │   ├── pipeline.py         # Demucs + FFmpeg separation/encode/validate
│   │   ├── worker.py           # single worker loop + sweeps + signals
│   │   └── errors.py           # safe error code catalog
│   └── tests/
│       ├── test_api.py, test_validation.py, test_pipeline.py,
│       │   test_db.py, test_cleanup.py, test_frontend.py   # fast tests
│       ├── test_real_demucs.py           # 4 real-model tests (marker: real)
│       └── fixtures/                     # CC0 singing excerpt + README
└── frontend/
    ├── Dockerfile              # node build → nginx-unprivileged runtime
    ├── nginx.conf              # proxy, streaming, Range, safe JSON errors, headers
    ├── nginx-security-headers.conf
    ├── vite.config.js          # Vite + /api dev proxy + Vitest jsdom config
    ├── package.json / package-lock.json
    └── src/
        ├── App.jsx             # five-state UI orchestration, selection validation
        ├── api.js              # config/upload XHR/job fetch + ApiError mapping
        ├── hooks/useConfig.js, hooks/useSeparationJob.js
        ├── components/         # UploadPanel, ExportOptions, AudioPlayer,
        │                       # ProcessingPanel, ResultPanel, ErrorPanel, Icons
        ├── lib/audio.js, lib/errors.js
        ├── styles.css, main.jsx, index.html
        └── *.test.jsx, lib/audio.test.js, test/setup.js
```

---

## Troubleshooting

- **First upload takes ~10–20 s even for a short clip** — expected on CPU (model load + padded Demucs window). Subsequent jobs also load the model per run; queueing is intentional.
- **`The separator is busy` / HTTP 503/429** — queue is full or API temporarily unavailable. Wait and retry; raise `MUSIX_MAX_QUEUE_SIZE` only if the host has resources for queued uploads.
- **Job fails with `INSUFFICIENT_RESOURCES` / timeout** — free disk (`MUSIX_MIN_FREE_DISK_MB`) or increase `MUSIX_PROCESSING_TIMEOUT_SECONDS`; reduce input length or use GPU.
- **WAV over 50 MB / Nginx 413** — raise `MUSIX_MAX_FILE_SIZE_MB` and `client_max_body_size` in `frontend/nginx.conf`, rebuild web (`docker compose up -d --build web`). For 10-minute WAVs expect >100 MB.
- **Worker restart appears slow** — Docker's `stop_grace_period` is 30 s to let a running step notice SIGTERM; if force-killed during processing, the next worker startup marks that job `WORKER_INTERRUPTED` (retryable) and cleans its work dir while keeping queued jobs.
- **Empty page/API 503 after start** — API healthcheck waits up to its start period; check `docker compose ps`, `docker compose logs api worker web`. Web depends on API being healthy.
- **Need a clean slate** — `make clean` removes the `musix_data` volume, all outputs, and job rows; rebuild afterward with `make up`.

---

## Licenses and third-party notices

- **Demucs 4.0.1** code is MIT licensed. Its **pretrained weights** (including `htdemucs`) are distributed by upstream Meta/FAIR with an unresolved license caveat: the upstream README notes training on MusDB/Meta internal data and that weights are likely subject to non-commercial/research terms (CC-BY-NC-style). Review the current upstream license/terms before commercial use or redistribution; swap in a model whose weights you are licensed to use if needed.
- **PyTorch / torchaudio** (BSD-style), **FFmpeg** (LGPL/GPL components depending on build; Debian's package includes GPL components such as libmp3lame/libx264), **soundfile** (BSD-3-Clause with bundled libsndfile LGPL), **FastAPI/uvicorn/pydantic** (MIT/BSD), **React/Vite/Vitest** (MIT), **Nginx** (BSD-2-Clause) are separate dependencies under their own licenses. Review them before redistributing container images.
- Test singing fixture `singing_twinkle_cc0.ogg` is a 73 KB excerpt from a CC0 1.0 recording; attribution and source details are in `backend/tests/fixtures/README.md`.
- No license has been assigned to this project's own source code; add one before publishing or redistributing.
