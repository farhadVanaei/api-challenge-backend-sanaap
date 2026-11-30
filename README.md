# Document Management API

Private document storage built with Django REST Framework. Document metadata is stored in PostgreSQL. File bytes are stored in a private MinIO bucket. Clients download files through short-lived presigned URLs.

After `docker compose up -d`, open:

- Swagger: `http://localhost:8080/api/docs/`
- Jaeger: `http://localhost:16686/`
- Django admin: `http://localhost:8080/admin/`

These use the default ports. `HTTP_PUBLISH_PORT` changes the Swagger and admin host port. `JAEGER_PUBLISH_PORT` changes the Jaeger port.

## Architecture and directory structure

HTTP handlers stay thin. Views validate input, check permissions, and call `DocumentService`. The service owns upload, update, delete, download, audit, and notification rules. Repositories own the queries. Object storage is selected by `get_object_storage()`; the MinIO implementation is `MinioStorage`.

```text
apps/
├── accounts/          # login, user management, role assignment
└── dms/
    ├── models/
    ├── repositories/
    ├── services/
    ├── storage/
    ├── serializers/
    ├── views/
    ├── permissions/
    ├── filters/
    ├── tasks/
    ├── tests/
    ├── consumers.py
    ├── middleware.py
    └── routing.py
config/                # settings, ASGI, Celery, OpenAPI
docker/                # entrypoint and Nginx config
```

Roles are Django groups (`Admin`, `Editor`, `Viewer`) with Django permissions. The API does not implement a separate authorization framework.

## Technologies

- Django and Django REST Framework
- Simple JWT
- PostgreSQL
- MinIO
- Redis
- Celery
- Django Channels
- drf-spectacular
- Gunicorn with Uvicorn workers
- Nginx
- OpenTelemetry and Jaeger

## Environment variables

Copy the sample file and change every secret:

```bash
cp .env.example .env
```

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Django secret. Required. |
| `DEBUG` | `1` for local debugging, `0` for deployment. |
| `ALLOWED_HOSTS` | Comma-separated hostnames. |
| `CSRF_TRUSTED_ORIGINS` | Origins allowed to use the Django admin. |
| `USE_HTTPS` | Set `1` behind HTTPS so secure cookies and SSL redirect turn on. |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Database credentials. |
| `POSTGRES_HOST`, `POSTGRES_PORT` | Database location. Compose overrides the host to `db`. |
| `REDIS_PASSWORD` | Redis password. Use letters and numbers only; it is placed in Redis URLs. |
| `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` | Celery Redis URLs. |
| `REDIS_URL` | Channel-layer Redis URL. |
| `MINIO_ENDPOINT` | Host:port used by Django. Compose overrides this to `minio:9000`. |
| `MINIO_PUBLIC_ENDPOINT` | Host:port placed in presigned URLs. Browsers must be able to reach it. |
| `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY` | MinIO credentials. The secret must be at least 8 characters. |
| `MINIO_BUCKET` | Private bucket name. Default `documents`. |
| `MINIO_SECURE`, `MINIO_PUBLIC_SECURE` | `1` to use TLS for the internal or public endpoint. |
| `MINIO_REGION` | Region used when signing download URLs. Default `us-east-1`. |
| `MAX_UPLOAD_BYTES` | Maximum accepted file size. Default 10 MB. |
| `PRESIGNED_URL_EXPIRY_SECONDS` | Presigned URL lifetime. Default 300. |
| `PAGE_SIZE` | Default page size. Default 10. |
| `JWT_ACCESS_MINUTES`, `JWT_REFRESH_DAYS` | Token lifetimes. |
| `OTEL_ENABLED` | `true` exports traces. `false` leaves the API and workers running with no exporter. |
| `OTEL_SERVICE_NAME` | `dms-api` for the web process, `dms-celery` for the worker. WebSocket spans use `dms-channels`. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Collector URL. Compose sets `http://otel-collector:4318`. |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf`. |
| `OTEL_TRACES_EXPORTER` | `otlp`. Metrics and logs stay off. |
| `OTEL_TRACES_SAMPLER` | Default `parentbased_traceidratio`. A child span follows its parent. |
| `OTEL_TRACES_SAMPLER_ARG` | Sampling ratio from 0 to 1. `1.0` keeps every trace. |
| `JAEGER_PUBLISH_PORT` | Host port for the Jaeger UI. Default 16686. |

Nginx allows request bodies up to 20 MB. If you raise `MAX_UPLOAD_BYTES` above that, raise `client_max_body_size` in `docker/nginx.conf` as well.

Do not commit `.env`.

## Local installation

Install Python 3.12, PostgreSQL, Redis, and MinIO, then:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` so `POSTGRES_HOST`, `REDIS_*`, and `MINIO_ENDPOINT` point at the local services. For day-to-day work set `DEBUG=1`.

```bash
python manage.py migrate
python manage.py ensure_bucket
python manage.py collectstatic --noinput
python manage.py runserver
```

The API is at `http://127.0.0.1:8000/`. `runserver` serves HTTP and WebSockets because Daphne is installed.

## Docker installation

From the project root, with Docker Compose v2:

```bash
cp .env.example .env
docker compose build
docker compose up -d
docker compose ps
docker compose logs -f web
```

- API through Nginx: `http://localhost:8080/`
- API directly on Gunicorn: `http://localhost:8000/`
- Swagger: `http://localhost:8080/api/docs/`
- Django admin: `http://localhost:8080/admin/`
- MinIO console: `http://localhost:9001/`
- MinIO S3 API: `http://localhost:9000/`
- Jaeger UI: `http://localhost:16686/`
- PostgreSQL on the host: `localhost:5432`
- Redis on the host: `localhost:6379`

If one of those host ports is already taken, change the matching `*_PUBLISH_PORT` value in `.env` and start again. Compose signs download URLs with `localhost` and `MINIO_PUBLISH_PORT`.

The Compose file uses `pgsty/silo` for MinIO. The old `minio/minio` images are no longer published for anonymous pulls. The container still runs the MinIO server command and the same environment variables.

Stop the stack:

```bash
docker compose down
```

Stop it and delete the database and object volumes:

```bash
docker compose down -v
```

Inspect a service:

```bash
docker compose logs web
docker compose logs celery
docker compose exec web python manage.py showmigrations
```

The web container runs migrations, creates the MinIO bucket, and collects static files before Gunicorn starts. Celery starts after the web health check passes. PostgreSQL, Redis, and MinIO data are kept in named volumes.

Production runs with `DEBUG=0`. Gunicorn serves the ASGI application so HTTP and WebSockets share one process model. Nginx proxies both.

## Database migrations

Apply migrations on the host:

```bash
python manage.py migrate
```

Inside Compose they run automatically. To run them again:

```bash
docker compose exec web python manage.py migrate
```

Create new migrations after model changes:

```bash
python manage.py makemigrations
```

## Creating an admin user

A superuser can use the API and the Django admin at `http://localhost:8080/admin/`. Superusers are not limited by the Editor or Viewer groups. Signing in to the admin also requires an active staff account. An Editor or Viewer who is given staff access can only do what that role already allows: an Editor cannot delete documents, read the audit log, or manage users, and a Viewer can only look at document metadata. Audit rows stay read-only for every account, including a superuser. The document page links to a short-lived download URL after the permission check.

```bash
python manage.py createsuperuser
```

In Docker:

```bash
docker compose exec web python manage.py createsuperuser
```

Create a normal user in the admin UI or the API, then assign a role:

```bash
python manage.py assign_role jane Editor
docker compose exec web python manage.py assign_role jane Admin
```

`assign_role` does not change a superuser. Role changes apply on the next API request; a new token is not required.

## Authentication

`POST /api/auth/token/` with JSON:

```json
{"username": "jane", "password": "a-long-password"}
```

The response contains `access` and `refresh`. Send the access token on later requests:

```http
Authorization: Bearer <access>
```

Refresh it with `POST /api/auth/token/refresh/` and `{"refresh": "<refresh>"}`.

Example:

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/api/auth/token/ \
  -H 'Content-Type: application/json' \
  -d '{"username":"jane","password":"a-long-password"}' | python -c 'import json,sys; print(json.load(sys.stdin)["access"])')

curl -s http://localhost:8080/api/documents/ -H "Authorization: Bearer $TOKEN"
```

## User roles and permissions

| Action | Admin | Editor | Viewer |
| --- | --- | --- | --- |
| List and retrieve documents | yes | yes | yes |
| Download documents | yes | yes | yes |
| Upload documents | yes | yes | no |
| Update documents | yes | yes | no |
| Delete documents | yes | no | no |
| View audit records | yes | no | no |
| Create users and assign roles | yes | no | no |

Documents are visible to every user who has one of these roles. They are not limited to the uploader.

Only an Admin can assign roles. User create and update serializers do not accept `is_superuser`, `is_staff`, or `groups`. Sending those fields has no effect. A user cannot change their own role unless they are an Admin. Superuser accounts are managed with `createsuperuser` and the Django admin, not the role endpoint.

Deactivate a user with `PATCH /api/users/{id}/` and `{"is_active": false}`. Inactive users cannot obtain a usable session.

## API endpoints

| Method | Path | Who |
| --- | --- | --- |
| POST | `/api/auth/token/` | public |
| POST | `/api/auth/token/refresh/` | public |
| GET, POST | `/api/users/` | Admin |
| GET, PATCH | `/api/users/{id}/` | Admin |
| PATCH | `/api/users/{id}/role/` | Admin |
| GET, POST | `/api/documents/` | GET: any role. POST: Admin, Editor |
| GET, PATCH, DELETE | `/api/documents/{id}/` | GET: any role. PATCH: Admin, Editor. DELETE: Admin |
| GET | `/api/documents/{id}/download/` | any role |
| GET | `/api/audit-logs/` | Admin |
| GET | `/api/audit-logs/{id}/` | Admin |
| GET | `/api/schema/` | public |
| GET | `/api/docs/` | public |
| GET | `/api/redoc/` | public |
| GET | `/health/` | public |
| WebSocket | `/ws/documents/?token=<access>` | any role |

List filters:

- `title` contains, case-insensitive
- `original_filename` contains, case-insensitive
- `content_type` exact
- `uploaded_by` user id
- `created_after` and `created_before` as ISO-8601 datetimes
- `page` page number

Upload example:

```bash
curl -s -X POST http://localhost:8080/api/documents/ \
  -H "Authorization: Bearer $TOKEN" \
  -F 'title=Report' \
  -F 'description=Quarterly report' \
  -F 'file=@report.pdf'
```

Allowed types are PDF, DOC, DOCX, XLS, XLSX, PPT, PPTX, TXT, CSV, PNG, JPG, JPEG, GIF, and WEBP. The extension, declared content type, and file signature are checked. The stored object key is a random id. The original filename is metadata and is not used as the storage path.

Download example:

```bash
curl -s http://localhost:8080/api/documents/<id>/download/ \
  -H "Authorization: Bearer $TOKEN"
```

The response contains `url` and `expires_in`. Fetch the file from `url` before it expires. The API response does not include the internal object key as its own field. A presigned URL still contains that unguessable key in the S3 path; that is how MinIO signs the request.

Create a user:

```bash
curl -s -X POST http://localhost:8080/api/users/ \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"username":"jane","password":"Long-password-1","email":"jane@example.com","role":"Editor"}'
```

Assign a role:

```bash
curl -s -X PATCH http://localhost:8080/api/users/2/role/ \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"role":"Viewer"}'
```

Audit records are written for upload, update, delete, and download. They store the user, document id, time, and a small metadata object. They do not store passwords, tokens, file bytes, or storage credentials. The audit API is read-only.

## Swagger documentation

- Swagger UI: `http://localhost:8080/api/docs/`
- ReDoc: `http://localhost:8080/api/redoc/`
- OpenAPI schema: `http://localhost:8080/api/schema/`

In Swagger, choose **Authorize** and enter `Bearer <access>` (include the word Bearer if the UI does not add it). The schema describes the upload body, the download response, filters, and which calls require a token.

The **Notifications** tag documents `GET /ws/documents/`. That entry is the WebSocket contract: the `token` query parameter and the `DocumentNotification` message. **Try it out** cannot open the socket. Connect with the client examples in [Document notifications](#document-notifications).

## MinIO configuration

The bucket is private. The application never adds a public-read policy.

`MINIO_ENDPOINT` is the address Django uses for uploads and deletes. Inside Compose that is `minio:9000`. `MINIO_PUBLIC_ENDPOINT` is the address signed into download URLs. Compose sets it to `localhost` plus `MINIO_PUBLISH_PORT` (9000 unless you change it). If clients are somewhere else, publish that port and set the public endpoint to a hostname they can resolve. The signature includes the host, so rewriting the URL after signing will not work.

Create the bucket without starting the whole API:

```bash
python manage.py ensure_bucket
```

The command retries for a short time while MinIO starts.

## Running Celery

On the host, with Redis running and `.env` loaded by Django:

```bash
celery -A config.celery worker --loglevel=info
```

In Compose the `celery` service uses the same image and command. After a successful upload, the worker checks that the stored object exists and that its size matches the metadata. A failure is logged and the document is marked `failed`. This task is the place to add a malware scanner later. Status changes from that task are not pushed over the WebSocket; refetch the document.

If deleting the object fails after the database row is removed, a second task retries the deletion.

## Document notifications

`DocumentNotificationConsumer` pushes a JSON message to every connected client when a document is created or updated. The same contract is in Swagger under **Notifications**. Swagger cannot open the socket.

Connect through Nginx:

```text
ws://localhost:8080/ws/documents/?token=<access>
```

On the API process directly, use the web port (`8000` unless `WEB_PUBLISH_PORT` is different) and the same path. Use the access token from `POST /api/auth/token/`, not the refresh token. Admin, Editor, and Viewer can connect. The socket closes with code `4401` when the token is missing, invalid, or belongs to a user who cannot view documents.

The client does not send commands. The server sends one JSON text frame per event:

```json
{"event": "document.created", "document_id": "...", "title": "Report", "updated_at": "2026-01-01T00:00:00+00:00"}
```

`event` is `document.created` after an upload is committed, or `document.updated` after an update is committed. Deletes are not sent. Celery processing-status changes are not sent; refetch the document for those. Messages do not include file bytes, object keys, or storage credentials. A socket that is already open is not disconnected if that user's role is removed; the next connection checks the current role.

Get a token, then listen. In another terminal, upload or update a document and the listener prints the message.

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/api/auth/token/ \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"your-password"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["access"])')
```

Browser:

```javascript
const socket = new WebSocket(`ws://localhost:8080/ws/documents/?token=${accessToken}`);
socket.onmessage = (message) => {
  const notification = JSON.parse(message.data);
  console.log(notification.event, notification.document_id, notification.title);
};
```

Python. The `websockets` package is already installed with the API:

```python
import asyncio
import json
import os
import websockets


async def listen():
    url = "ws://localhost:8080/ws/documents/?token=" + os.environ["TOKEN"]
    async with websockets.connect(url) as socket:
        print(json.loads(await socket.recv()))


asyncio.run(listen())
```

Channels uses Redis DB 2. Celery uses DB 0 and DB 1. The API process uses Uvicorn, which needs the `websockets` package to accept this upgrade. Nginx proxies `/ws/` with an upgrade timeout of one hour.

## Tracing with OpenTelemetry and Jaeger

The API and the Celery worker send traces to an OpenTelemetry Collector. The collector forwards them to Jaeger. Application code does not talk to Jaeger directly.

Python packages are pinned in `requirements.txt`: OpenTelemetry API, SDK, and the OTLP HTTP exporter `1.45.2`, plus instrumentation `0.66b2` for Django, ASGI, psycopg, Redis, Celery, logging, and urllib3. Compose runs `otel/opentelemetry-collector-contrib:0.166.0` and `jaegertracing/jaeger:2.23.0`. Collector config is `monitoring/otel-collector/config.yaml`. Jaeger config is `monitoring/jaeger/config.yaml`. Service names are `dms-api`, `dms-celery`, and `dms-channels`.

```text
Django / Celery / Channels
        |
        v
OpenTelemetry SDK
        |
        v
otel-collector:4318
        |
        v
Jaeger UI  http://localhost:16686
```

The API process is ASGI, so the image also installs `opentelemetry-instrumentation-asgi`. That package lets the Django instrumentation open one server span per HTTP request. Health checks are excluded with `OTEL_PYTHON_DJANGO_EXCLUDED_URLS=health`. Spans cover the HTTP request, permission checks, document service calls, repository calls, PostgreSQL (through the psycopg instrumentation), MinIO operations, Celery tasks, and WebSocket notifications. A document upload keeps the same trace from the request into the background task. The notification span is a child of that trace and is stored under the service name `dms-channels`.

Traces do not contain file bytes, passwords, tokens, or presigned URLs.

Jaeger starts with the Compose stack. Open [http://localhost:16686](http://localhost:16686). The host port is `JAEGER_PUBLISH_PORT` in `.env`; the default is `16686`. If the page does not load, run `docker compose up -d` from the project root.

In the search form, set **Service** to `dms-api` and choose **Find Traces**. Worker spans are under `dms-celery`. WebSocket notification spans are under `dms-channels`. Open a `POST /api/documents/` trace to see the upload, the MinIO span, the audit span, and the Celery task. Download traces include `DocumentService.download_document` and `MinIO.presign_download`.

Generate a trace:

```bash
TOKEN=$(curl -s -X POST http://localhost:8080/api/auth/token/ \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"your-password"}' | python3 -c 'import json,sys; print(json.load(sys.stdin)["access"])')
curl -s -X POST http://localhost:8080/api/documents/ \
  -H "Authorization: Bearer $TOKEN" \
  -F 'title=Trace sample' -F 'file=@report.pdf;type=application/pdf'
```

Jaeger keeps spans in Badger on the `jaeger_data` volume for 48 hours. The Jaeger process runs as root so it can create that volume; the image itself has no shell to fix ownership. The collector batches exports so a request is not held open while Jaeger is contacted. If the collector is down, the request still finishes and the export error is logged.

Turn tracing off without removing containers:

```bash
# in .env
OTEL_ENABLED=false
```

Then recreate `web` and `celery`. Sampling stays on the parent decision. Lower `OTEL_TRACES_SAMPLER_ARG` below `1.0` to keep only a fraction of new traces.

## Running tests

Tests use SQLite, an in-memory channel layer, and a fake storage class. They do not need PostgreSQL, Redis, or MinIO.

```bash
python manage.py test --settings=config.settings_test
```

Run one area:

```bash
python manage.py test apps.dms.tests.test_services --settings=config.settings_test
python manage.py test apps.dms.tests.test_permissions --settings=config.settings_test
```

## Pre-commit checks

Ruff lints and formats Python. Bandit checks application code for common security issues. Vulture reports dead code at 80% confidence or higher, so Django hooks that the framework calls by name stay in place.

```bash
pip install -r requirements-dev.txt
pre-commit install
pre-commit run --all-files
```

## Common troubleshooting

**`Set the SECRET_KEY environment variable`.** Copy `.env.example` to `.env` or export `SECRET_KEY`.

**`DisallowedHost`.** Add the hostname you are using to `ALLOWED_HOSTS`.

**Web container restarts during startup.** Read `docker compose logs web`. Migrations wait for PostgreSQL. `ensure_bucket` waits for MinIO. The MinIO secret must be at least 8 characters.

**Upload returns 503.** Django cannot reach `MINIO_ENDPOINT`. Inside Compose it must be `minio:9000`, not `localhost`.

**Download URL does not open.** `MINIO_PUBLIC_ENDPOINT` is a host the caller cannot reach, or the URL has expired. Set the public endpoint to the published MinIO address and request a new URL.

**Upload returns 400 for a valid office file.** The extension, content type, and file signature must agree. A renamed file is rejected.

**403 after assigning a role.** The user is authenticated but lacks that permission. Confirm the group with `python manage.py assign_role <username> <Admin|Editor|Viewer>`. Editor cannot delete or manage users. Viewer cannot upload.

**401.** The access token is missing, expired, or the user is inactive. Log in again.

**WebSocket closes immediately.** The query parameter must be the access token, and the user must be an Admin, Editor, or Viewer.

**Celery is not updating `processing_status`.** Check `docker compose logs celery`. The worker must stay running and log `ready`. The broker URL must include the Redis password and the hostname `redis` inside Compose. Celery 5.7 needs `redis` 6.1 or newer; this project pins 6.4.0.

**Nginx returns 413.** The file is larger than 20 MB. Raise `client_max_body_size` and `MAX_UPLOAD_BYTES` together.

## Known limitations

- Presigned URLs contain the random object key in the path. They expire and cannot be used as a permanent public link.
- Browsers pass the access token in the WebSocket query string. Keep access tokens short-lived so proxy logs are less useful.
- File checks use the extension, the declared content type, and a short signature. They are not a malware scanner.
- Audit rows cannot be edited through the API or Django admin. A database operator can still change them.
- Tests run on SQLite. Deployment uses PostgreSQL.
- Redis in this Compose file is password-protected and not configured for TLS.
# api-challenge-backend-sanaap
