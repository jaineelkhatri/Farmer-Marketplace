# Rural Produce Marketplace & Farmer-to-Buyer Portal

A Django + MongoDB (PyMongo) web application connecting local farmers directly with buyers for transparent produce listings, enquiries, and purchase orders.

## Architecture Overview

- **Authentication & Sessions**: Django `contrib.auth` + SQLite (`db.sqlite3`) for user credentials and session management.
- **Marketplace Data**: MongoDB via PyMongo (`marketplace/db.py`) using six collections:
  - `users`
  - `farmers`
  - `buyers`
  - `products`
  - `orders`
  - `enquiries`
- **Roles**:
  - **Farmer**: Create, edit, and delete own produce listings; view and respond to buyer enquiries; accept, complete, or reject incoming orders (`Pending → Accepted → Completed`, or `Pending → Rejected`).
  - **Buyer**: Browse/filter produce catalog, send enquiries to farmers, place purchase orders with atomic stock reservation, and cancel pending orders.
  - **Administrator**: Full CRUD management for farmers, buyers, products, orders, and enquiries, plus live dashboard analytics.

## Prerequisites

- Python 3.11+
- MongoDB (local MongoDB Community Server or MongoDB Atlas cluster)

## Setup & Installation

1. **Create and activate a virtual environment**:
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   # macOS / Linux:
   source .venv/bin/activate
   ```

2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**:
   Copy `.env.example` to `.env` and update values as needed:
   ```bash
   cp .env.example .env
   ```
   Required variables in `.env`:
   - `SECRET_KEY` — Django secret key
   - `DEBUG` — `True` for development, `False` for production
   - `ALLOWED_HOSTS` — comma-separated hostnames (e.g. `localhost,127.0.0.1`)
   - `MONGO_URI` — MongoDB connection string (e.g. `mongodb://localhost:27017/` or Atlas `mongodb+srv://...`)
   - `MONGO_DB_NAME` — MongoDB database name (default: `rural_produce_marketplace`)

4. **Initialize Django auth database**:
   ```bash
   python manage.py migrate
   ```

5. **Seed sample data (optional, recommended for development)**:
   ```bash
   python manage.py seed_marketplace
   # Or reset MongoDB collections before seeding:
   python manage.py seed_marketplace --clear
   ```
   Seeded sample accounts:
   - **Admin**: `admin` / `admin123`
   - **Farmers**: `farmer_ramesh` / `farmer123`, `farmer_sita` / `farmer123`
   - **Buyers**: `buyer_anita` / `buyer123`, `buyer_vikram` / `buyer123`

## Running the Application

Start the development server:
```bash
python manage.py runserver
```
Open `http://127.0.0.1:8000/` in your browser.

## Verification & Testing

Run Django system checks and the automated test suite:
```bash
python manage.py check
python manage.py test
```
Note: Unit tests use `unittest.mock` (`FakeCollection`) to mock MongoDB operations so they run reliably without requiring a live MongoDB connection.

## Packaging / Source Submission Note

`.gitignore` excludes `.env`, `db.sqlite3`, `.venv/`, and `__pycache__/`. Before sharing a source archive, ensure `.env`, `db.sqlite3`, and any `__pycache__/` directories are omitted.
