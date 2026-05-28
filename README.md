# Invoice Monitor

An agent-less Python worker skeleton for monitoring a shared Exchange 365 mailbox for invoice emails.

## Phase 1 — Skeleton

Phase 1 builds the project skeleton with:

- Configuration loading from environment variables (`INVMON_*` prefix)
- Logging setup (console output)
- SQL Server connection via pyodbc
- Automated SQL migration runner (files in `sql/`)
- Microsoft Graph app-only authentication via MSAL
- Worker state tracking (`dbo.WorkerState` table)
- Scan window calculation (backfill vs. overlap)

## Phase 2 — Inbox Intake

Phase 2 adds inbox scanning and candidate case creation:

- Scans the shared mailbox for messages with attachments since `scan_from`
- Groups messages by `conversationId` before any case processing
- Checks existing case in DB per conversation:
  - **Sent** — skipped entirely (terminal)
  - **`HasInvoice = 0`** — legacy row deleted (confirmed non-invoice from a previous run)
  - **Active non-Sent** — continues with message-level filtering
  - **No case** — continues with message-level filtering
- **Invoice-gated case creation** — a case is only created/updated if a PDF attachment is classified as an invoice
- Messages are filtered in order: not shared mailbox → internal sender → has attachments → PDF attachment → classified as invoice
- Logs counts: messages scanned, received vs. sent, conversations in window, triggers fired
- **Fail-fast** — any Graph or SQL error aborts the cycle, records the error in `WorkerState`, and does not update `LastSuccessfulRunAt`

### What Phase 2 intentionally does **not** do

- PDF text extraction or parsing
- LLM-based invoice classification
- Email forwarding logic
- Sent folder correlation
- Status transition engine beyond creating `New` cases
- Downloading attachment contents

## Phase 3 — PDF Extraction & LLM Classification

Phase 3 adds PDF text extraction and LLM-based invoice classification:

- **Downloads PDF attachment content** from Graph (base64-decoded `contentBytes`)
- **Extracts text** via PyMuPDF (`fitz`) with configurable page and character limits
- **Staged heuristic classification** — three-tier output:
  - **`"invoice"`** (score ≥ 80 with at least one anchor signal) — bypasses LLM, stored directly
  - **`"not_invoice"`** (score < 45) — bypasses LLM, no case created
  - **`"probable_invoice"`** (score ≥ 45 but no anchor, or score between 45–79 with anchor) — sent to LLM for deeper analysis
- **Anchor signals** — four high-confidence signals required for automatic `"invoice"` classification:
  `invoice_label`, `invoice_number_pattern_observed`, `invoice_date_label`, `customer_billing_section`
- **16 signal definitions** across regex and keyword-group patterns covering:
  invoice labels, invoice number patterns, dates, billing sections, order references, payment terms,
  line items, totals, tax/VAT, bank details, part numbers, contact blocks, and more
- **Sends extracted text to a local LLM** (Ollama-compatible `/api/chat` endpoint) for structured JSON classification, only when heuristic result is `"probable_invoice"`
- **Stores the result** — `HasInvoice`, `InvoiceClassificationJson`, and `LastCheckedAt` on the `InvoiceCases` record
- **Per-message commit** — each message's classification is saved immediately; a mid-batch failure does not lose prior work
- **Low-confidence filtering** — classifications below `INVMON_INVOICE_CONFIDENCE_THRESHOLD` are discarded

### LLM Requirements

The worker sends prompts to a locally running Ollama instance (or any OpenAI-compatible `/api/chat` endpoint). The LLM must return strict JSON:

```json
{
  "is_invoice": true,
  "confidence": 85,
  "reason": "Contains invoice number INV-12345, total amount $1,234.56, and payment terms.",
  "signals": ["invoice_number", "total_amount", "payment_terms"]
}
```

### Setting Up Ollama

```bash
# Install Ollama (Linux)
curl -fsSL https://ollama.com/install.sh | sh

# Pull a model
ollama pull llama3.2

# Verify the API works
curl http://localhost:11434/api/chat -d '{"model":"llama3.2","messages":[{"role":"user","content":"hello"}],"stream":false}'
```

### What Phase 3 intentionally does **not** do

- OCR on scanned PDFs (PyMuPDF text extraction only — requires machine-readable text)
- Invoice data parsing beyond classification (no line-item extraction, no vendor normalization)
- Automatic forwarding or routing of classified invoices
- Sent folder correlation
- Status transitions beyond setting `HasInvoice`

## Phase 4 — Sent Folder Correlation & Status Updates

Phase 4 adds status tracking via Sent Items correlation:

- **Queries open invoice cases** — `HasInvoice = 1` with `Status IN ('New', 'Pending', 'Overdue')`
- **Searches mailbox** by `conversationId`
- **Detects external forwarding** — finds the first recipient whose domain is not in `INVMON_INTERNAL_DOMAINS` (To → CC priority)
- **Pure status engine** — `determine_status` decides: Sent (found external forward), Overdue (threshold exceeded), or Pending
- **Per-case commit** — each status update is saved immediately; a mid-batch failure preserves prior updates
- **Sent overrides Overdue** — if a case is both overdue and was forwarded externally, status is Sent

### Status Transitions

- **New** (initial Phase 2 upsert) → **Pending** or **Sent** or **Overdue** (Phase 4)
- **Pending** → **Sent** (external forward found) or **Overdue** (timeout)
- **Overdue** → **Sent** (external forward found on subsequent run)
- **Sent** — terminal; no further status changes unless manually reset

### What Phase 4 intentionally does **not** do

- Create new email drafts or send forwarded invoices
- Detect fresh-thread forwarding (replies vs. new messages)
- Multiple external recipient disambiguation (picks first external in To, then CC)
- Re-scan previously closed (`Sent`) cases

## Processing Flow

The worker processes the shared mailbox case-centrically and invoice-gated:

```
1. Scan mailbox for messages since scan_from (receivedDateTime)
2. Classify direction (received vs. sent) per message
3. Group messages by conversationId
4. For each conversation:

   a. Check for existing case in dbo.InvoiceCases

   b. Existing case rules:
      - HasInvoice = 0 → delete legacy row, skip conversation
      - Status = Sent   → skip conversation (terminal)
      - Active non-Sent → continue to message filtering
      - No case         → continue to message filtering

   c. For each message in the conversation (received order):
      i.   Skip if sender is the shared mailbox (sent message)
      ii.  Skip if sender domain is external
      iii. Skip if no attachments
      iv.  Fetch attachment metadata, skip non-PDF
      v.   For each PDF attachment:
           - Download content
           - Extract text (PyMuPDF)
           - Run heuristic classification
           - If "probable_invoice": send to LLM
           - If result is invoice (confidence ≥ threshold):
             create/update case + store classification
           - If not invoice: skip (no case created)

   d. If an active case exists after classification:
      - Run status completion check (Phase 4)
        → Sent / Overdue / Pending

5. For all open cases not in the scan window:
   - Run status completion check (Phase 4)
```

Key constraints:
- **Sent is terminal** — never reopened, never reprocessed
- **Invoice-gated** — cases are only created from PDFs classified as invoices
- **Non-invoice PDFs** leave no trace in the DB
- **Existing non-Sent cases** re-check for new invoice PDFs on every cycle
- **Legacy `HasInvoice=0` rows** are cleaned up on encounter
- **Debug logging** at each decision point (set `INVMON_LOG_LEVEL=DEBUG` for per-conversation tracing)

## Prerequisites

- **Python 3.10+**
- **ODBC Driver 18 for SQL Server** (install separately — see below)
- Access to a SQL Server instance
- Azure AD app registration with:
  - Microsoft Graph `Mail.Read` application permission
  - A client secret
- A shared Exchange 365 mailbox

### Installing ODBC Driver 18 on Ubuntu/Debian

```bash
curl https://packages.microsoft.com/keys/microsoft.asc | apt-key add -
curl https://packages.microsoft.com/config/ubuntu/22.04/prod.list > /etc/apt/sources.list.d/mssql-release.list
apt-get update
ACCEPT_EULA=Y apt-get install -y msodbcsql18
```

## Setup

```bash
# Clone and enter the project directory
cd invoice-monitor

# Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install the project and development dependencies
pip install -e ".[dev]"
```

## Environment Variables

All configuration is via environment variables prefixed with `INVMON_`. Set them before running the worker.

```bash
export INVMON_APP_ENV="dev"
export INVMON_WORKER_NAME="invoice-monitor"
export INVMON_SQLSERVER_CONNECTION_STRING="DRIVER={ODBC Driver 18 for SQL Server};SERVER=sqlserver.company.local;DATABASE=InvoiceMonitor;UID=invoice_monitor_user;PWD=change-me;TrustServerCertificate=yes;"
export INVMON_GRAPH_TENANT_ID="00000000-0000-0000-0000-000000000000"
export INVMON_GRAPH_CLIENT_ID="00000000-0000-0000-0000-000000000000"
export INVMON_GRAPH_CLIENT_SECRET="change-me"
export INVMON_GRAPH_SHARED_MAILBOX="invoices@company.com"
export INVMON_SCAN_OVERLAP_MINUTES="10"
export INVMON_INITIAL_BACKFILL_PERIOD="today"
export INVMON_APP_TIMEZONE="UTC"
export INVMON_OVERDUE_THRESHOLD_HOURS="24"
export INVMON_INTERNAL_DOMAINS="company.com,subsidiary.com,company.onmicrosoft.com"
export INVMON_LOCAL_LLM_ENDPOINT="http://localhost:11434"
export INVMON_LOCAL_LLM_MODEL="llama3.2"
export INVMON_LOCAL_LLM_TIMEOUT_SECONDS="120"
export INVMON_PDF_MAX_PAGES="3"
export INVMON_PDF_MAX_CHARS="12000"
export INVMON_INVOICE_CONFIDENCE_THRESHOLD="70"
export INVMON_LOG_FILE="/var/log/invoice-monitor/invoice-monitor.log"
export INVMON_LOG_LEVEL="INFO"
```

Alternatively, copy `.env.example` and source it:

```bash
cp .env.example .env
source .env
```

## Running the Worker

```bash
source .env  # if using .env file
python -m invoice_monitor.main
```

On a successful run you will see log output similar to:

```
2026-05-20T12:00:00 [INFO] invoice_monitor.main: Starting invoice-monitor worker: invoice-monitor
2026-05-20T12:00:00 [INFO] invoice_monitor.main: Connecting to SQL Server
2026-05-20T12:00:00 [INFO] invoice_monitor.main: Running SQL migrations
2026-05-20T12:00:00 [INFO] invoice_monitor.main: Authenticating to Microsoft Graph
2026-05-20T12:00:00 [INFO] invoice_monitor.main: Graph authentication verified
2026-05-20T12:00:00 [INFO] invoice_monitor.worker_state: Scan window: 2026-05-19 12:00:00+00:00 to 2026-05-20 12:00:00+00:00
2026-05-20T12:00:00 [INFO] invoice_monitor.worker_state: Marked worker as started
2026-05-20T12:00:00 [INFO] invoice_monitor.worker_state: Scanning mailbox for messages since 2026-05-20T04:00:00+00:00
2026-05-20T12:00:00 [INFO] invoice_monitor.worker_state: Messages scanned: 42
2026-05-20T12:00:00 [INFO] invoice_monitor.worker_state: Messages received: 30, Messages sent: 12
2026-05-20T12:00:00 [INFO] invoice_monitor.worker_state: Conversations in window: 28
2026-05-20T12:00:00 [INFO] invoice_monitor.worker_state: Triggers fired: 5
2026-05-20T12:00:00 [INFO] invoice_monitor.worker_state: Marked worker as completed successfully
2026-05-20T12:00:00 [INFO] invoice_monitor.main: Worker completed successfully
```

## Scan Window Behavior

The scan window (`scan_from`) determines how far back the worker looks for new messages.

- **First run** (no `WorkerState` row yet): `scan_from` is computed from `INVMON_INITIAL_BACKFILL_PERIOD` (e.g. `today`, `yesterday`, `this_week`, `last_week`, `this_month`, `last_month`, `this_year`) in `INVMON_APP_TIMEZONE` and converted to UTC.
- **Subsequent runs** (`LastSuccessfulRunAt` exists): `scan_from = LastSuccessfulRunAt - INVMON_SCAN_OVERLAP_MINUTES`

The overlap prevents missed messages due to clock drift or delivery delays between runs.

The backfill period only applies on the very first run. After the first successful completion, `LastSuccessfulRunAt` is set and all future scans use the overlap window.

To force a re-backfill (e.g. after changing the backfill period or debugging), clear the worker's `LastSuccessfulRunAt`:

```sql
UPDATE dbo.WorkerState SET LastSuccessfulRunAt = NULL WHERE WorkerName = 'invoice-monitor';
```

The next run will then use the backfill period again.

## Running Tests

```bash
pytest
```

Tests use mocked dependencies — no real SQL Server or Microsoft Graph required.

## Project Layout

## Production Deployment (Ubuntu / systemd)

These instructions deploy the worker as a systemd oneshot service triggered by a systemd timer.

### Prerequisites

- Ubuntu 22.04+
- Python 3.10+
- ODBC Driver 18 for SQL Server (see [above](#installing-odbc-driver-18-on-ubuntudebian))
- Access to a SQL Server instance
- Azure AD app registration with `Mail.Read` Graph permission and a client secret
- A shared Exchange 365 mailbox
- (Optional) Local Ollama instance for LLM classification

### Deployment Steps

```bash
# 1. Create system user
sudo useradd --system --user-group --home-dir /opt/invoice-monitor --no-create-home invoice-monitor

# 2. Create app directory
sudo mkdir -p /opt/invoice-monitor
sudo chown invoice-monitor:invoice-monitor /opt/invoice-monitor

# 3. Create secrets directory
sudo mkdir -p /opt/secrets/invoice-monitor
sudo chmod 750 /opt/secrets/invoice-monitor

# 4. Copy project files (adjust path to your build artifact)
sudo cp -r src/ sql/ pyproject.toml /opt/invoice-monitor/
sudo chown -R invoice-monitor:invoice-monitor /opt/invoice-monitor

# 5. Create Python virtual environment and install
sudo -u invoice-monitor python3 -m venv /opt/invoice-monitor/.venv
sudo -u invoice-monitor /opt/invoice-monitor/.venv/bin/pip install /opt/invoice-monitor

# 6. Verify ODBC Driver 18 is installed
odbcinst -q -d -n "ODBC Driver 18 for SQL Server" \
  || echo "Install ODBC Driver 18 — see instructions above"

# 7. Copy and edit environment file
sudo cp deploy/systemd/invoice-monitor.env.example \
  /opt/secrets/invoice-monitor/invoice-monitor.env
sudo chown root:invoice-monitor /opt/secrets/invoice-monitor/invoice-monitor.env
sudo chmod 640 /opt/secrets/invoice-monitor/invoice-monitor.env
# Edit the file with your actual secrets:
sudo editor /opt/secrets/invoice-monitor/invoice-monitor.env

# 8. Test manual run
sudo -u invoice-monitor /opt/invoice-monitor/.venv/bin/python \
  -m invoice_monitor.main --health-check

# 9. Install systemd service and timer
sudo cp deploy/systemd/invoice-monitor.service /etc/systemd/system/
sudo cp deploy/systemd/invoice-monitor.timer /etc/systemd/system/
sudo systemctl daemon-reload

# 10. Enable and start the timer
sudo systemctl enable invoice-monitor.timer
sudo systemctl start invoice-monitor.timer

# 11. Verify the timer is active
sudo systemctl status invoice-monitor.timer

# 12. Check logs after the next run
journalctl -u invoice-monitor.service --since "5 minutes ago"
journalctl -u invoice-monitor.timer --since "5 minutes ago"
```

### Health Check

Test connectivity without running the full worker cycle:

```bash
sudo -u invoice-monitor /opt/invoice-monitor/.venv/bin/python \
  -m invoice_monitor.main --health-check
```

The health check:
- Loads configuration (exits 1 on invalid config)
- Connects to SQL Server and runs `SELECT 1`
- Authenticates to Microsoft Graph
- Pings the local LLM endpoint (warning only — does not fail the check)
- Exits 0 on success, non-zero on failure
- Does **not** run migrations, scan the inbox, or update WorkerState

### Log File (Optional)

Set `INVMON_LOG_FILE` to enable rotating file logging alongside journald:

```bash
export INVMON_LOG_FILE="/var/log/invoice-monitor/invoice-monitor.log"
```

Create the log directory with correct permissions:

```bash
sudo mkdir -p /var/log/invoice-monitor
sudo chown invoice-monitor:invoice-monitor /var/log/invoice-monitor
```

The file handler rotates at 10 MB with 5 backups retained.

### Timer Schedule

The timer runs every hour by default with `Persistent=true`, so missed runs catch up after downtime. Edit `/etc/systemd/system/invoice-monitor.timer` to change the schedule, then run:

```bash
sudo systemctl daemon-reload
sudo systemctl restart invoice-monitor.timer
```

See [systemd.time(7)](https://www.freedesktop.org/software/systemd/man/latest/systemd.time.html) for calendar expression syntax.

```
invoice-monitor/
  pyproject.toml          # Project metadata and dependencies
  .env.example            # Example environment variables
  README.md               # This file
  deploy/
    systemd/
      invoice-monitor.service      # systemd oneshot service
      invoice-monitor.timer        # systemd timer (hourly)
      invoice-monitor.env.example  # Example env file for /opt/secrets/
  sql/
    001_init.sql          # Initial database schema
    002_widen_sent_to_address.sql
  src/
    invoice_monitor/
      __init__.py
      main.py             # Entry point — orchestrates the lifecycle + health-check
      config.py           # Settings from INVMON_ environment variables
      logging_setup.py    # Console + optional rotating file logging
      graph_client.py     # MSAL app-only auth + inbox scanning + attachment metadata
      filtering.py        # Domain parsing, sender matching, PDF detection
      pdf_extract.py      # PyMuPDF text extraction from PDF bytes
      invoice_heuristics.py # Term/filename matching for invoice hints
      invoice_classifier.py # Ollama LLM client for invoice classification
      repository.py       # WorkerState + InvoiceCases CRUD operations
      migrations.py       # SQL migration runner
      status_engine.py    # Pure status determination (Sent / Overdue / Pending)
      worker_state.py     # Worker lifecycle, scan window, inbox intake + classification + status pipeline
  tests/
    __init__.py
    test_config.py
    test_graph_client.py
    test_filtering.py
    test_repository.py
    test_migrations.py
    test_worker_state.py
    test_main.py
```
