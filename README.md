# SMART ENTRY – School QR Pass Management

A Flask starter application for school-event guest registration, QR pass PDFs, gate scanning, duplicate prevention, and attendance export.

## Important deployment note
This bundle defaults to SQLite for local evaluation. SQLite on one laptop is **not** a multi-device production setup. For 2–3 simultaneous gates, deploy with a managed PostgreSQL database by setting `DATABASE_URL`, use HTTPS, and test concurrent scans before the event. Do not use real guest data until deployment security and access controls have been reviewed.

## Requirements
- Windows 10/11
- Python 3.10+
- Internet connection for browser libraries and QR camera scanning
- Webcam or phone camera

## Run locally (PowerShell)
```powershell
cd SmartEntry
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```
Edit `.env`: set a long random `SECRET_KEY` and change `ADMIN_PASSWORD` to a strong unique password.

Then:
```powershell
python app.py
```
Open http://127.0.0.1:5000

Default username is `admin`; password is the value you set in `.env`. Change it before running.

## First use
1. Sign in.
2. Create an event.
3. Add guests manually or import a CSV/XLSX with `name` column and optional `category`, `mobile`.
4. Download individual pass PDFs or the bulk PDF.
5. Open the scanner while signed in, select the gate, and scan.
6. View reports and download attendance CSV.

## Production checklist before a real school event
- Set `DATABASE_URL` to managed PostgreSQL.
- Deploy behind HTTPS; camera access on phones generally requires HTTPS.
- Replace the starter single-admin login with named admin and gate-operator accounts, password reset, and role-specific permissions.
- Add rate limiting, login lockout, backups, audit review, and retention/deletion policy.
- Keep guest personal data minimal; avoid collecting mobile numbers unless necessary.
- Test duplicate scans from two devices at nearly the same time.
- Test printer layout, camera permissions, Wi-Fi coverage, and a manual fallback procedure.
- Restrict public access to guest lists and reports.
- Do not put names, phone numbers, or other personal details inside QR codes.

## Current starter limitations
- One configured admin account; gate selection is recorded, but separate operator accounts are not yet provisioned.
- CSV/XLSX import is basic; inspect your spreadsheet before importing.
- The scanner uses a browser library from a CDN and needs network access.
- Bulk PDF uses one pass per page, not multi-up A4 printing.
- Event/pass cancellation UI, edit/delete workflows, and full audit administration are future build stages.
- Reports display the latest 300 scan records; CSV exports the complete guest attendance list.
