# Cognevance Enterprise ERP & Analytics

A Flask ERP for employee, inventory, sales, finance and analytics management.

## Local setup

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`.

## Render configuration

**Build command:**

```bash
pip install -r requirements.txt
```

**Start command:**

```bash
gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 120
```

The Flask application entry point is `app.py`; the Flask object is named `app`.

The included `render.yaml` defines the web service and PostgreSQL database. The repository may also be deployed manually by creating a PostgreSQL database and attaching it to a Render Web Service.

## Required environment variables

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string supplied by Render |
| `SECRET_KEY` | Long random value used to sign Flask sessions |
| `RENDER` | Set to `true` to enable production configuration |
| `SESSION_COOKIE_SECURE` | Set to `true` for HTTPS deployment |
| `BOOTSTRAP_ADMIN_EMAIL` | Optional first administrator email |
| `BOOTSTRAP_ADMIN_PASSWORD` | Optional first administrator password |

Never commit credentials or secret values.

## Health checks

- `GET /health` returns `{"status":"healthy"}` with HTTP 200.
- `GET /health/db` returns database connectivity status and HTTP 503 when the database cannot be reached.

## Database behavior

At startup, SQLAlchemy safely runs `db.create_all()`, creating missing tables without deleting existing tables or records. PostgreSQL URLs beginning with `postgres://` are normalized to `postgresql://`. PostgreSQL engines use connection pre-ping and recycling.

## Roles

- `employee`: dashboard, sales and analytics
- `manager`: all modules
- `admin`: all modules

Public registration creates employee accounts only. Use the optional bootstrap variables once for an initial administrator, then remove or rotate the password environment variables if no longer needed.

## Tests

```bash
python -m unittest test_app.py
```

## API

Authenticated `GET /api/summary` returns revenue, expenses, profit, employee count and inventory item count.
