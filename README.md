# FindIT — Campus Lost & Found

FindIT is a campus lost-and-found web app where students can report lost or found items and browse reports. Item data is stored in a Neon PostgreSQL database, and uploaded photos are hosted on Cloudinary.

## Features

- Student registration and login.
- Submit lost and found item reports (sign-in required).
- Browse reports with item details and photos.
- Upload item photos to Cloudinary.
- Admin dashboard with report totals and tools to edit or delete items.
- Submit item claims and review them through the admin dashboard.

## Tech Stack

- **Backend:** Python, Flask, Flask-Login
- **Database:** Neon PostgreSQL with Flask-SQLAlchemy and Psycopg
- **Image storage:** Cloudinary
- **Frontend:** HTML, CSS, JavaScript, and Jinja templates

## Getting Started

### 1. Clone the repository

```bash
git clone https://github.com/lakshaykhanna16/findit-campus.git
cd findit-campus
```

### 2. Create and activate a virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

On Windows PowerShell, activate it with:

```powershell
.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file in the project root with these three variables:

```dotenv
SECRET_KEY=replace-with-a-random-secret
DATABASE_URL="postgresql://USER:PASSWORD@HOST/DATABASE?sslmode=require"
CLOUDINARY_URL="cloudinary://API_KEY:API_SECRET@CLOUD_NAME"
```

- `SECRET_KEY`: A private key used to protect Flask sessions. Generate one with `python -c "import secrets; print(secrets.token_hex(32))"`.
- `DATABASE_URL`: The PostgreSQL connection URL from your Neon project. Use the pooled connection URL if your deployment benefits from connection pooling.
- `CLOUDINARY_URL`: The Cloudinary URL from your Cloudinary dashboard, used for item photo uploads.

Replace the example values with your own credentials. Keep `.env` private and never commit it; `.env` files are excluded by `.gitignore`.

### 5. Run the application

```bash
python app.py
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). The app creates its database tables in Neon when it starts.

### Create an admin account

With the virtual environment active and `.env` configured, run:

```bash
flask --app app create-admin
```

Follow the prompts to set the admin name, email, and password. Admins can manage item reports from the dashboard.

### One-time handover codes

Before deploying the handover-code workflow, run
[`migrations/handover-code.sql`](migrations/handover-code.sql) once against the
Neon PostgreSQL database (for example, in the Neon SQL Editor). `db.create_all()`
creates missing tables but does not add these columns to an existing `claims`
table. The migration only adds nullable code fields, an attempt counter, and a
unique index; it does not remove or rewrite existing claim data.

The application stores an HMAC hash for verification and an encrypted copy so
the claimant can view the active code in My Claims. Both are protected using the
configured `SECRET_KEY`; keep that key stable and private. Changing it
invalidates active codes, which admins can then regenerate for approved claims.

## Project Structure

```text
findit-campus/
├── app.py                  # App configuration and startup
├── extensions.py           # Database initialization
├── models.py               # User, Item, and Claim models
├── routes/
│   ├── __init__.py
│   ├── auth.py             # Register, login, and logout
│   ├── items.py            # Browse, report, edit, and delete items
│   ├── claims.py           # Submit and review claims
│   └── admin.py            # Dashboard and item moderation
├── utils/
│   ├── __init__.py
│   └── decorators.py       # Admin access decorator
├── templates/
│   ├── base.html
│   ├── browse.html
│   ├── claim.html
│   ├── index.html
│   ├── login.html
│   ├── my_claims.html
│   ├── partials/
│   │   └── profile_menu.html
│   ├── register.html
│   ├── report.html
│   └── admin/
│       ├── claims.html
│       ├── dashboard.html
│       ├── edit.html
│       └── manage.html
├── static/
│   ├── admin/
│   │   ├── admin.css
│   │   ├── claims.css
│   │   └── edit.css
│   ├── css/
│   │   ├── my_claims.css
│   │   └── profile_menu.css
│   ├── js/
│   └── images/
├── .env
└── requirements.txt
```

## Team

- **Project Lead:** Lakshay Khanna
- **Team Member:** Manisha
