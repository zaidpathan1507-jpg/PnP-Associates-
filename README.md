# P & P Associates

Internal audit and ZED surveillance workspace built with React, TypeScript, Tailwind CSS, FastAPI and PostgreSQL.

## Local setup on Windows

On a workstation where the local Python and PostgreSQL runtime has already been prepared, run `./start-local.ps1` from the project root to start PostgreSQL, apply migrations, and serve the API. Start the frontend in a second terminal with `npm run dev`. For a new database, run `./start-local.ps1 -CreateAdmin` once and choose your own administrator ID, email, and password in the terminal. Use your email to sign in.

If port 8000 is already in use, set `PP_DEV_API_PORT=8001` in a root `.env.development.local` file and run `./start-local.ps1 -ApiPort 8001`. The Vite frontend uses the same local API port.

Use Node.js 22.12+ and Python 3.12. Start Docker Desktop and run these commands from the project root. An existing PostgreSQL instance can also be used by setting `DATABASE_URL` in `backend/.env`.

```powershell
docker compose up -d db
Set-Location backend
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Populate `JWT_SECRET` in `backend/.env` with a random value. The following command sets the field in the endpoint’s environment file without printing the secret. Run it once after copying the example. Changing the secret invalidates existing sign-ins.

```powershell
.\.venv\Scripts\python -c "from pathlib import Path; from secrets import token_urlsafe; p=Path('.env'); lines=p.read_text().splitlines(); p.write_text('\n'.join('JWT_SECRET='+token_urlsafe(48) if line=='JWT_SECRET=' else line for line in lines)+'\n')"
.\.venv\Scripts\python -m alembic upgrade head
.\.venv\Scripts\python -m app.manage create-admin --id YOUR_ADMIN_ID --name "Your Full Name" --email "your-email@example.com"
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Use your actual administrator ID, name and email. The bootstrap command prompts for the password with input hidden. It creates the first administrator only and ships with no default accounts. Administrator and assessor IDs are case-insensitive. Set the password to at least 12 characters.

In another terminal, run these commands from the project root. Open http://localhost:5173 and sign in using the administrator credentials. Create assessor accounts under **Assessors**.

```powershell
npm ci
npm run dev -- --port 5173 --strictPort
```

### Run FastAPI in Docker instead

After copying `backend/.env.example` to `backend/.env` and setting `JWT_SECRET`, run this from the project root. This starts PostgreSQL, builds the FastAPI image, runs Alembic and starts the API only after the migration succeeds.

```powershell
docker compose -f compose.yaml -f compose.runtime.yaml up --build -d api
Invoke-RestMethod http://127.0.0.1:8000/api/v1/health/ready
```

On a new database, run the first-administrator command with the same Compose files and `exec api python -m app.manage create-admin` followed by the ID, name and email. Start the React preview with `npm run dev` from the project root. The default Docker database is `db:5432` inside the container. If you change the Compose PostgreSQL password, set `PP_CONTAINER_DATABASE_URL` to the matching URL before starting the stack.

## Access and deployment

- Administrators manage assessor accounts and view surveillance, payments, audit projects, assignments, invoices, invoice items and recorded activity. The administrator dashboard also opens the assessor form, creates audit projects and generates printable bills.
- Under **ZED Surveillance → Add record**, an administrator selects an active assessor, enters the ZED and company details and attaches the original PNG, JPEG or WebP screenshot. The record, screenshot and activity event are saved in one transaction. Verification starts pending and OCR confidence remains empty until a measured value is available.
- An assessor can sign up from the sign-in page with a name, email and password and sign in immediately. Assessor IDs are assigned for internal records. Administrators can deactivate accounts under **Assessors**.
- Administrators and assessors sign in with their email. Each account needs its own email address. Assessors see their own surveillance records, screenshots and payment information.
- Passwords use Argon2id. The API validates the JWT and the associated database session on each protected request. The default session lasts 60 minutes. Logout removes the current session and deactivation revokes every session for that account.
- Browser API traffic stays on the site origin. In production, serve `dist/` with SPA fallback and reverse proxy `/api/` to FastAPI on the same HTTPS origin. Set `ENVIRONMENT=production`, `APP_ORIGINS` to the exact HTTPS origin, and supply the JWT secret and database credentials through the server environment. Use a private PostgreSQL endpoint and set proxy/body limits for the application. Only trust forwarded client addresses from your own reverse proxy.

## Assessor screenshot OCR

Sign in as an active assessor, open **My surveillance**, and choose **Upload screenshots**. Drop or select up to 10 PNG, JPG or JPEG screenshots at a time. Each file can be up to 5 MB and 24 megapixels. Open each original, review the extracted rows, fill any missing values and choose Full or NC for completed work. Add a row when OCR misses an ID. Confirm each screenshot to save its new rows together. The review marks existing ZED IDs and repeated rows within the current screenshot, and checks again when you edit an ID. The same screenshot bytes are rejected even under a different filename.

The Docker API image includes Tesseract and its English model. For a native installation, use Tesseract on PATH or set `TESSERACT_CMD` to its executable. On Windows, the default `OCR_ENGINE=auto` uses built-in English OCR when Tesseract is absent. Windows OCR returns positions and text, so the preview asks the assessor to verify all extracted values and leaves stored numeric confidence empty. See [Tesseract installation options](https://tesseract-ocr.github.io/tessdoc/Downloads). Set `OCR_ENGINE=tesseract` to require Tesseract, `OCR_LANGUAGE` to an installed Tesseract language, and `OCR_TIMEOUT_SECONDS` to adjust processing time.

The parser in `backend/app/core/zed_ocr.py` supports visible ZED prefixes, explicitly labelled IDs and numeric IDs in a recognised ZED ID column. It reads labelled fields and aligned table columns. Numeric dates are interpreted as day-first or ISO year-first. Unknown and ambiguous fields stay blank. ZED portal layout rules can be tuned using real screenshots without changing the upload and confirmation API.

## Manage surveillance records

Open **ZED Surveillance** as an administrator to review all records, or **My surveillance** as an assessor to review your own. Search by ZED ID, assessor, location or company. Use **Apply filters** for the date range, assessor, location and status, and select a column header to sort. Administrators can select an assessor's name in the table or use **Manage records** on the assessor's profile.

Choose **NC** or **Full** in the Status column to mark a record complete. Use **Edit** to correct the ZED ID, date, location or company, and **View** to open the original screenshot. Each status change appears in **Reports → Activity log** with the user, time, previous status and new status. These controls use the existing surveillance and activity tables.

## Manage audit projects

In **Audit projects**, select **Create project**. Use a suggested project type such as ZED Surveillance or Flipkart Audit, or type a new label. Saved types become suggestions for later projects. Assign active assessors, select an existing project worker, or enter new worker names. Project workers are managed by administrators and have no sign-in account.

On the project details page, switch between Pending, In Progress, Completed and On Hold, add people, and log completed external work with an optional screenshot. For ZED work, link surveillance records to the project from **Assessors → assessor profile**. Progress counts completed linked ZED records and units logged for external work. Enter a target at creation for a progress percentage.

Use **Manage payments** on a project page to open its assignment balances. The project payment rate is a per-unit reference. Project expenses include the total payable across assignments and historical project entries, grouped by currency. New projects use INR.

The project data uses migration `0008_audit_project_management`. Existing project and payment IDs are retained.

## Payment Management

Open **Payment Management** or **Manage payments** from a project. Set the total payable and payable date for each assigned assessor or worker. Use **Payment** to record any installment with its date, method and reference. The outstanding balance is the total payable minus posted payments. A payable is Paid when the balance reaches zero, Partially Paid when some amount has been received, and Unpaid when nothing has been received. Rows without an entered payable are marked separately.

Select a person's name for their project ledger, running totals per currency and transaction history. Assessors see their own ledger from **My payments**. The management page filters by status, person, project, and payable or payment date. Displayed balances reflect all transactions, and the Excel export includes the matching balances and dated transactions.

Use **History → Correct** to correct or void a recorded payment. Changes record the user, time, before and after values, and reason. Posting, corrections and settlements lock the assignment before checking the balance. The app records payments already made through the selected method.

Migration `0009_payment_balances` derives starting assignment payables from existing paid and outstanding entries in each currency. Historical unassigned payments remain visible as standalone entries, and earlier entries may have an empty payment method.

## Invoice generation

Open **Bill Generation → Generate invoice** and enter the client name, billing date and amount. In **Optional billing details**, add the client address, service description, project, tax amount and description, due date or payment terms where applicable. Review the live PDF and issue the invoice. The server assigns the unique number on issue. Use **Download PDF** or **Print** on the invoice page. The invoice register supports client name, number, date, amount and status filters.

The default issue currency is INR. Tax is recorded only when entered. Invoice receipt status is maintained on the invoice page. **Issue correction** generates a new number for a current unpaid invoice and requires a reason. The original bill and its stored PDF remain available, with links in both directions. Paid invoices require a recorded receipt reversal before correction. Invoices with linked payment records are blocked from correction until those links are resolved. Changes appear in the invoice's activity history.

### Integrate the official bill format

Copy `backend/invoice-template.example.json` to a private configuration location and set `INVOICE_TEMPLATE_PATH` in the backend environment. Add only verified address, tax ID, contact, payment and logo information. Omitted values remain out of the document. The example config controls the heading, accent, paper, margins, section order and optional business fields. A logo should be a base64 PNG or JPEG without a data URL prefix. For a layout beyond these options, adapt `backend/app/core/invoice_document.py`, which renders separately from invoice numbering, payments and corrections.

New invoices store the template snapshot and PDF at issuance. Existing bills from earlier versions without an archived PDF can be downloaded using the default document layout.

## Assessor dashboard

After signing in, assessors see their name, Assessor ID and personal surveillance counts. Today's completed records use the surveillance date in India Standard Time. Locations covered counts unique, non-empty locations in completed records.

Choose **Upload screenshot** on **My Dashboard** to select PNG or JPEG screenshots from a mobile gallery or desktop files. Check the extracted fields before saving. **My Surveillance Records** provides date filters, and **My Screenshots** opens originals and their linked ZED records. **Assigned Projects**, **My Payments**, and **My Profile** show the signed-in assessor's information. Administrators continue to manage account and contact changes.

## Reporting and Excel exports

Open **Reports**, select a report type, set filters and choose **Download Excel**. Administrators can run all ten reports. Assessors can export only their own surveillance and payment data from **My reports**. Administrators can still review events under **Reports → Activity log**.

Surveillance reports filter by surveillance date and record location. Daily and monthly reports default to today and the current month in India Standard Time. The NC and Full report includes classified outcomes. Individual and all-assessor reports include assessor-level summaries, and location-wise reports group matching records by location.

Project reports filter by schedule overlap, and invoice reports filter by billing date. In these reports an assessor filter selects that assessor's projects. Project work and people counts follow that filter, while budget amounts remain whole-project amounts. For finance and project reports, the location filter uses the linked project's location.

Payment history filters transactions by the payment date and includes the current payable, paid and outstanding amounts for matching assignments. Its summary distinguishes amounts received in the period from current balances. The outstanding report filters current balances by payable date. Currency totals are kept separate. Reports include company, title, generation time, applied filters and serial numbers, with summary and detail sheets in the same workbook.

## Duplicate verification

The server compares the screenshot's SHA-256 hash with stored hashes before OCR and again during confirmation. Crop or re-export changes can produce a different hash. Extracted IDs from those images still go through the ZED ID check.

The database generates one comparison key per ZED ID. It ignores case and outer whitespace, standardizes dash characters and separator spacing, and treats `ZED123`, `ZED 123`, `ZED/123`, and `ZED-123` as the same prefixed ID. Standalone numeric IDs and leading zeros remain distinct where they appear in the input. Existing record values stay as entered.

Owners and administrators see the original record link, upload time and verification result. Other assessors see a duplicate flag. Confirming a mixed screenshot saves only new records. A concurrent ZED ID conflict skips the conflicting row. A concurrent screenshot hash conflict rolls back the whole second upload, including its new rows.

## Database migrations and relationships

Run `alembic upgrade head` from `backend` before starting the API. `python -m app.manage init-db` applies the same migrations. For an existing database, back up the database, stop application writers and use the existing `DATABASE_URL`. The baseline adopts the original unversioned tables, and the upgrade preserves user UUIDs, password hashes, sessions, payments, surveillance and screenshots. Skip `create-admin` if the account already exists.

- Each assessor profile references an assessor-role user. Surveillance, payment records and project assignments reference the assessor profile. Existing sign-in IDs stay in `users.login_id`.
- A surveillance record stores its UUID, ZED ID, assessor, location, surveillance date, upload time, completion status, original screenshot, OCR confidence from 0 to 1 and verification status. An original screenshot can be linked to multiple records in the same assessor's confirmed upload. The browser review is bound to the current session and the hash of the original bytes. Unknown historical locations, upload timestamps and original screenshots remain empty. If a legacy record has exactly one screenshot, it becomes the original reference.
- Unique indexes enforce the generated ZED ID key and the SHA-256 hash of stored screenshot bytes. A migration stops if historical IDs collide under the new comparison rules. Resolve those records with the data owner before reapplying.
- Projects have unique assessor assignments, and invoices can have multiple numbered line items. Line totals are generated from quantity and unit price. Payments linked to an assignment must match its assessor. Payments linked to an invoice must match its currency.
- Business foreign keys restrict changes to referenced keys and prevent deleting parents with dependent records. Account deactivation and invoice status changes preserve history. Login-session cleanup can cascade when an otherwise unreferenced user is removed. The administrative API records assessor creation, registration and status changes in the activity log.
- Migration revisions do not offer destructive downgrades. Use a backup for recovery and a new Alembic revision for future schema changes.

## Checks

In **Assessors**, search by name or Assessor ID and open a profile to review work, project assignments, screenshots and payments. Assign an audit project in the profile, then use **Change project** on a surveillance row to associate it with that project. The project, location, completion and date controls filter the surveillance records and screenshot references. Payment history uses date and project filters, and balances show all-time outstanding amounts by currency. **Download Excel** exports all matching rows across pages, including a sheet of screenshot IDs.

Apply Alembic through `0012_immediate_assessor_signup` when upgrading an existing database.

The dashboard defaults to the last 30 days and supports custom ranges of up to 366 days. Surveillance and payment entries use their recorded dates. Uploads and today’s count use India Standard Time. The assessor total includes profiles created by the range end and historical profiles without a recorded creation date. The active project total includes projects currently marked active whose dates overlap the range. Paid and outstanding payment totals use explicit payment statuses and are grouped by currency. Full and NC use explicit surveillance outcomes. The migration copies historical Full and NC labels where available, and generic completed records remain unclassified.

Run the backend and browser suites using the commands below. Set `TEST_DATABASE_URL` to a disposable PostgreSQL database where the test user can create a schema.

## Workspace controls

Use the search icon or **Ctrl+K** to find accessible pages, surveillance, original screenshots, projects and payment references. Administrators can also find people and invoices. Search and notification data are scoped on the server. The notification bell opens pending verification and outstanding payment balances. Administrators can open a pending record, inspect its screenshot and verify or reject it. Pending balances are grouped by currency.

Open **Settings** for administrator accounts, recent activity and duplicate upload logs. Administrators can create additional administrator accounts and activate or deactivate them. A deactivation asks for confirmation and revokes the account's sessions and reset links. An administrator cannot deactivate their own account. Duplicate logs retain the actor, type, time and number of matches. The detailed activity log remains available under **Reports**.

### Password recovery and runtime secrets

For email recovery, set `RESET_PUBLIC_URL` to the same origin listed in `APP_ORIGINS`. Use HTTPS outside local development. Set `SMTP_HOST`, `SMTP_PORT` and `SMTP_FROM` for a TLS-wrapped SMTP endpoint, usually port 465, and set `SMTP_USERNAME` and `SMTP_PASSWORD` when authentication is required. Only active accounts with a unique recovery email receive a link. Reset links expire after 20 minutes, can be used once, and revoke existing sessions and reset links after use.

When SMTP is unavailable or a recovery email is shared, a trusted operator who has verified the recipient can generate a recovery link in a private interactive terminal from `backend`. Use the configured public origin and deliver the link privately to the verified account holder.

```powershell
python -m app.manage reset-link --id YOUR_SIGN_IN_ID
```

Keep `DATABASE_URL`, `JWT_SECRET`, SMTP credentials and any invoice-template secrets in the deployment secret store or environment. Local `backend/.env` is ignored by Git. Production startup rejects the default database credentials, short signing keys and HTTP app origins. Limit access to the database, its storage and backups. If serving behind a reverse proxy, configure Uvicorn's `--forwarded-allow-ips` with only your proxy's addresses, and configure the proxy to sanitize client address headers. Disable proxy headers for direct FastAPI exposure. Shared API quotas use five-minute windows. Tune `API_REQUESTS_PER_WINDOW` for the expected traffic and `API_EXPENSIVE_PER_WINDOW` for OCR and exports.

Screen captures and project evidence are held in private PostgreSQL columns. The API checks ownership and role before serving them and sends no-store response headers. The screenshot endpoints validate decoded file type, complete image data, pixel dimensions and a 5 MB limit. OCR accepts still PNG and JPEG files. Preserve the reverse proxy's request size limit with enough room for an encoded 5 MB screenshot and its review metadata.

### Database backup and recovery

Run from `backend` in the same environment as the API. PostgreSQL client tools must be available on PATH, or set `PP_PG_BIN` to their directory. Use client tools matching the server's major version. Choose a private directory on a filesystem that supports hard links. Restrict access, encrypt backups at rest and schedule backups with the deployment's operator tooling. The archive includes application data and stored documents.

```powershell
python -m app.backup backup "D:/private-backups/pp-associates-2026-11-26.dump"
```

Create an empty recovery database with a different name and inject its PostgreSQL URL as `POSTGRES_RESTORE_URL`. Restore only a trusted archive. The command refuses a target with existing objects and runs the restore in one transaction. Validate the recovered migration revision, record counts and screenshot access before switching the deployment's `DATABASE_URL`.

```powershell
python -m app.backup restore "D:/private-backups/pp-associates-2026-11-26.dump"
```

The logical archive restores application schemas and data. Provision PostgreSQL roles and server configuration separately. See [PostgreSQL pg_dump](https://www.postgresql.org/docs/current/app-pgdump.html) and [pg_restore](https://www.postgresql.org/docs/current/app-pgrestore.html).

## Release verification

The backend suite uses real PostgreSQL for integration tests. The browser suite launches the compiled React frontend and a separate FastAPI process over loopback HTTPS with production cookie settings. It runs Alembic, provisions one temporary administrator, and uses the UI to create assessors and business data. Both suites create uniquely named schemas and remove them after testing. Use an isolated test database and select the same OCR engine that will run in the target deployment.

### Install and test on Windows

Install Node.js 22.12 or later, Python 3.12, Chrome or Edge, and OpenSSL. OpenSSL from Git for Windows is detected at its standard path. Set `BROWSER_BIN` or `OPENSSL_BIN` to the full executable path for other installations. The backend also needs Tesseract with English training data or Windows English OCR. To test the production OCR engine, put Tesseract on PATH or set `TESSERACT_CMD`, then set `OCR_ENGINE=tesseract` in the terminal.

From the project root, run the following using Docker Desktop for the disposable PostgreSQL database. If you already have a dedicated test database, set `TEST_DATABASE_URL` to its PostgreSQL URL and skip the `docker` commands.

```powershell
npm ci
npm run build
$ppTestPassword = [Guid]::NewGuid().ToString('N')
docker run --detach --name pp-associates-test-db --publish 127.0.0.1:55433:5432 --env POSTGRES_USER=pp_test --env "POSTGRES_PASSWORD=$ppTestPassword" --env POSTGRES_DB=pp_test postgres:17-alpine
docker exec pp-associates-test-db pg_isready -h 127.0.0.1 -U pp_test -d pp_test
$env:TEST_DATABASE_URL = "postgresql+psycopg://pp_test:${ppTestPassword}@127.0.0.1:55433/pp_test"
Set-Location backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pytest -q -ra tests
.\.venv\Scripts\python.exe -m pytest -q -s ../tests
```

If `pg_isready` reports startup in progress, rerun it before testing. After the run, stop the disposable container with `docker stop pp-associates-test-db`. The browser suite expects Chromium to run with its normal sandbox. In an already-isolated, restricted QA runner that cannot spawn Chromium's sandbox, set `PP_BROWSER_NO_SANDBOX=1` only in the test process. The browser fixture uses a temporary profile, pins the temporary TLS certificate and restricts requests to loopback.

### Run the release tests on Linux with Tesseract

Use Python 3.12, Node.js 22.12 or later, Chrome or Chromium, OpenSSL, Tesseract with English data and a disposable PostgreSQL database. Set `TEST_DATABASE_URL` in the test shell to the disposable database URL using its real test credentials.

```bash
npm ci
npm run build
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export OCR_ENGINE=tesseract
tesseract --list-langs
.venv/bin/python -m pytest -q -ra tests
.venv/bin/python -m pytest -q -s ../tests
```

The English language code `eng` must appear in the Tesseract list. The release run requires the real OCR test to run. An OCR test skipped because the engine is unavailable leaves that configuration unverified.

### Browser acceptance coverage

| Requested workflows | What the browser test checks |
| --- | --- |
| 1–3 Administrator and assessor sign-in | Administrator redirect, production session cookie flags, administrator-created assessor accounts, and immediate email sign-in after self-service signup |
| 4–9 Upload, OCR, review, duplicates and outcomes | A PNG yields two ZED IDs, editing the location and choosing NC and Full persists, review is required, the renamed identical file is rejected, and a differently cropped image with the same IDs cannot create new records |
| 10–11 Search, history and screenshot | ID-filtered assessor lookup, work history, an image thumbnail and the original screenshot's exact byte digest |
| 12–14 Project and payments | Project creation with an assessor assignment, a ₹1,500 payable, a ₹500 installment leaving ₹1,000, and a final ₹1,000 payment that clears the balance and appears in history |
| 15–16 PDF and Excel | Live PDF preview, generated PDF download, and an assessor-filtered .xlsx workbook containing the expected records |
| 17–18 Restrictions and responsiveness | Another assessor cannot retrieve the private screenshot or record, administrator routes are blocked, mobile navigation opens and closes, and tested layouts fit at 390, 768 and 1366 pixels |
| 19 Restart persistence | A new FastAPI process uses the same PostgreSQL database and signing key. The existing session, work history, screenshot bytes, project balance and PDF bytes are rechecked. |

## Production deployment on a Linux host

Use Docker Engine with the Docker Compose plugin, a DNS hostname that points to the server, and inbound TCP ports 80 and 443. Caddy serves the React build, forwards `/api/` without rewriting it, handles application routes, limits request bodies and provisions HTTPS certificates. FastAPI and PostgreSQL are reachable only over Compose networks. PostgreSQL initializes a dedicated application database owner without cluster administrator privileges, and the migration service completes before FastAPI starts. Backups and the PostgreSQL and certificate volumes require persistent server storage.

From the project root, create a private environment file and generate three independent secrets. These commands leave existing nonempty values intact. Edit the hostname and certificate contact before running Compose.

```bash
umask 077
test -f .env.production || cp .env.production.example .env.production
python3 - <<'PY'
from pathlib import Path
from secrets import token_urlsafe
path = Path(".env.production")
keys = {"PP_DB_ADMIN_PASSWORD", "PP_DB_PASSWORD", "PP_JWT_SECRET"}
lines = path.read_text().splitlines()
path.write_text("\n".join(f"{line[:-1]}={token_urlsafe(48)}"
                          if line.endswith("=") and line[:-1] in keys else line for line in lines) + "\n")
PY
chmod 600 .env.production
nano .env.production
docker compose --env-file .env.production -f compose.production.yaml config --quiet
docker compose --env-file .env.production -f compose.production.yaml up --build -d
docker compose --env-file .env.production -f compose.production.yaml ps -a
docker compose --env-file .env.production -f compose.production.yaml logs migrate
docker compose --env-file .env.production -f compose.production.yaml exec api python -m alembic current
```

Use `exec api python -m app.manage create-admin` on the first deployment with a new database. Use your own identifier, name and email. The password prompt is interactive. On a previously populated database, use the existing administrator account.

```bash
docker compose --env-file .env.production -f compose.production.yaml exec api \
  python -m app.manage create-admin --id ADMIN-001 --name "Workspace Administrator" --email you@example.com
PP_SITE=workspace.example.com
curl --fail --retry 12 --retry-all-errors "https://$PP_SITE/api/v1/health/ready"
curl --fail --location --output /dev/null "https://$PP_SITE/login"
```

Use your deployed hostname for `PP_SITE`. The first command that checks readiness should return `{"status":"ready","database":"connected"}`. Confirm the migration service exited successfully and the local login and screenshot smoke checks pass through the public HTTPS hostname. For email delivery, create `.env.production-mail` with mode 600 and add the SMTP variables from `backend/.env.example`, then rerun Compose. Recovering by email requires an SMTP provider that supports implicit TLS.

### Upgrade and move an existing database

Stop application writers before taking the backup for an upgrade. Keep the previous release and take a custom-format backup. For an existing production stack, run the following from a Bash shell on the host. Protect the backup folder. Keep a copy off the host and test a restore before relying on the backup.

```bash
umask 077
mkdir -p backups
backup="backups/pp-associates-$(date -u +%Y%m%dT%H%M%SZ).dump"
docker compose --env-file .env.production -f compose.production.yaml stop web api
docker compose --env-file .env.production -f compose.production.yaml exec -T db \
  pg_dump -U postgres -d pp_associates --format=custom --no-owner --no-privileges > "$backup"
test -s "$backup"
docker compose --env-file .env.production -f compose.production.yaml up --build -d
docker compose --env-file .env.production -f compose.production.yaml logs migrate
```

To migrate from a separate existing PostgreSQL installation, take a custom-format `pg_dump` from the old database and start only the `db` service on a **fresh** production volume. Wait for the database to be healthy. Use the following to import into that empty application database before the API or migration service has run. The restore runs in one transaction. Keep the original database intact until you verify the migrated data.

```bash
docker compose --env-file .env.production -f compose.production.yaml up -d --wait db
docker compose --env-file .env.production -f compose.production.yaml exec -T db \
  pg_restore -U pp_app -d pp_associates --single-transaction --exit-on-error --no-owner --no-privileges < /private/path/pp-associates.dump
docker compose --env-file .env.production -f compose.production.yaml up --build -d
docker compose --env-file .env.production -f compose.production.yaml exec api python -m alembic current
```

Migration `0012_immediate_assessor_signup` activates previous pending signups with an available email. If another account already uses the address, the pending signup becomes inactive so an administrator can correct its email. Rejected and deactivated accounts keep their status. For recovery from a failed migration, restore the backup to a new empty database and verify using the previous release before moving traffic. Keep the same JWT signing key when restarting or redeploying if existing sessions should remain valid. Changing passwords in the Compose environment does not update PostgreSQL roles in an existing volume.
