# IntelliResolve AI — upgraded email intelligence project

## Features
- Seeded SQLite dataset containing 300 demo emails.
- Configurable category list.
- Rule-based category classification and explainable urgency scoring.
- Extraction of names, dates, reference numbers and requested actions.
- Related-message grouping using normalized subject/thread keys.
- Routing and next-step recommendations.
- Single-email review screen.
- Accuracy and misclassification report for emails with `true_category` labels.

## Backend (FastAPI)
```bash
cd backend
python -m venv venv
# Windows:
venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```
API: http://localhost:8000/api  
Swagger: http://localhost:8000/docs

## Frontend (React + Vite)
Open a second terminal:
```bash
cd frontend
npm install
npm run dev
```
Open the URL printed by Vite (usually http://localhost:5173).

## Environment
Frontend `.env`:
```
VITE_API_URL=http://localhost:8000/api
```
Backend `DATABASE_PATH` is optional. The default database is created automatically in `backend/intelliresolve.db`.

## Accuracy note
The included 300 records are synthetic demonstration emails. Their `true_category` values are pre-filled to demonstrate the reporting workflow, not independently human-validated ground truth. For a defensible project evaluation, have a reviewer label a held-out subset and report accuracy on that subset. The current classifier is transparent keyword/rule-based and should be tuned to the organization's actual email language.

## Deployment
- Render backend: set root directory `backend`, build command `pip install -r requirements.txt`, start command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
- Vercel frontend: set root directory `frontend`, build command `npm run build`, output directory `dist`. Add `VITE_API_URL` with your deployed backend URL plus `/api`.
- For persistent production data on Render, configure a persistent disk and set `DATABASE_PATH` to a file path on that disk. SQLite on an ephemeral filesystem will reset on redeploy.
