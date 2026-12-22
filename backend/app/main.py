from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
import sqlite3, re, os, csv, io
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

DB_PATH = os.getenv("DATABASE_PATH", str(Path(__file__).resolve().parent.parent / "intelliresolve.db"))
app = FastAPI(title="IntelliResolve AI API", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

DEFAULT_CATEGORIES = ["Complaint", "Request", "Payment", "Technical Support", "HR", "General"]
URGENT_TERMS = {"urgent": 3, "immediately": 3, "asap": 3, "critical": 3, "today": 2, "deadline": 2, "overdue": 2, "blocked": 2, "outage": 3, "cannot access": 2}
ROUTES = {
    "Complaint": ("Customer Support", "Acknowledge the complaint, investigate the issue, and provide an update."),
    "Request": ("Operations", "Confirm the requested action and assign an owner."),
    "Payment": ("Finance", "Verify the invoice or transaction and confirm payment status."),
    "Technical Support": ("IT Helpdesk", "Reproduce the issue, check logs, and contact the requester."),
    "HR": ("Human Resources", "Review the request confidentially and respond to the employee."),
    "General": ("General Queue", "Review the message and assign the appropriate owner.")
}

def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = db()
    con.execute("""CREATE TABLE IF NOT EXISTS emails(
        id INTEGER PRIMARY KEY AUTOINCREMENT, sender TEXT, subject TEXT, body TEXT,
        category TEXT, urgency TEXT, created_at TEXT, reference TEXT, labelled INTEGER DEFAULT 0,
        true_category TEXT, thread_id TEXT, extracted TEXT, reasons TEXT, route TEXT, next_step TEXT
    )""")
    con.execute("CREATE TABLE IF NOT EXISTS categories(name TEXT PRIMARY KEY)")
    if con.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 0:
        con.executemany("INSERT OR IGNORE INTO categories(name) VALUES(?)", [(x,) for x in DEFAULT_CATEGORIES])
    if con.execute("SELECT COUNT(*) FROM emails").fetchone()[0] == 0:
        seed_emails(con)
    con.commit()
    con.close()

def extract_fields(text):
    names = re.findall(r"\b(?:Mr|Mrs|Ms|Dr)\.?\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?", text)
    dates = re.findall(r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4})\b", text, re.I)
    refs = re.findall(r"\b(?:REF|TICKET|CASE|INV|ORDER)[-:# ]?[A-Z0-9-]{3,}\b", text, re.I)
    action_patterns = [
        r"\b(?:please|kindly)\s+([^.!?\n]{3,100})",
        r"\b(?:request|need|要求)\s+(?:you to )?([^.!?\n]{3,100})",
        r"\b(?:could you|can you)\s+([^.!?\n]{3,100})"
    ]
    actions = []
    for pattern in action_patterns:
        actions += re.findall(pattern, text, re.I)
    return {"names": list(dict.fromkeys(names)), "dates": list(dict.fromkeys(dates)),
            "reference_numbers": list(dict.fromkeys(refs)), "requested_actions": list(dict.fromkeys(a.strip() for a in actions))[:5]}

def classify(subject, body, categories):
    text = (subject + " " + body).lower()
    scores = {c: 0 for c in categories}
    terms = {
        "Complaint": ["complaint", "unhappy", "dissatisfied", "poor service", "issue not resolved", "refund"],
        "Request": ["request", "please provide", "please arrange", "kindly send", "need approval"],
        "Payment": ["invoice", "payment", "paid", "billing", "transaction", "refund", "amount due"],
        "Technical Support": ["error", "bug", "login", "system down", "cannot access", "password", "server", "outage"],
        "HR": ["leave", "salary", "payroll", "employee", "recruitment", "attendance", "hr"]
    }
    for cat, words in terms.items():
        if cat in scores:
            scores[cat] += sum(2 for word in words if word in text)
    if max(scores.values(), default=0) == 0 and "General" in scores:
        scores["General"] = 1
    chosen = max(scores, key=scores.get) if scores else "General"
    reasons = [f"Matched category keywords: {', '.join(w for w in terms.get(chosen, []) if w in text)}"] if scores.get(chosen, 0) else ["No strong category keyword matched; assigned to General."]
    return chosen, scores, reasons

def urgency(subject, body):
    text = (subject + " " + body).lower()
    score, reasons = 0, []
    for term, points in URGENT_TERMS.items():
        if term in text:
            score += points
            reasons.append(f"'{term}' detected (+{points})")
    if re.search(r"\b(today|tomorrow|within \d+ hours?)\b", text):
        score += 1
        reasons.append("Near-term time reference (+1)")
    if "?" in body:
        score += 0
    level = "High" if score >= 4 else ("Medium" if score >= 2 else "Low")
    if not reasons:
        reasons = ["No urgency keywords or near-term deadline detected."]
    return level, score, reasons

def thread_for(subject, body):
    clean = re.sub(r"^(re|fw|fwd):\s*", "", subject.strip(), flags=re.I).lower()
    return "TH-" + str(abs(hash(clean)) % 1000000)

def process_email(subject, body, categories):
    category, scores, cat_reasons = classify(subject, body, categories)
    level, score, urgency_reasons = urgency(subject, body)
    extracted = extract_fields(subject + "\n" + body)
    route, next_step = ROUTES.get(category, ROUTES["General"])
    return category, level, extracted, cat_reasons + [f"Urgency score: {score}."] + urgency_reasons, route, next_step

def seed_emails(con):
    first_names = ["Aarav", "Priya", "Rohan", "Ananya", "Vikram", "Meera", "Arjun", "Sneha", "Kiran", "Neha"]
    templates = [
      ("Complaint: service not resolved", "I am dissatisfied with the service. Please investigate and provide a resolution. Reference CASE-2026-104."),
      ("Payment confirmation required", "Please verify the invoice INV-2026-220 and confirm whether the payment was received by Dec 28, 2026."),
      ("Cannot access employee portal", "The login system shows an error and I cannot access my account. This is critical; please fix it immediately."),
      ("Leave request approval", "I request leave from 25/12/2026 to 27/12/2026. Kindly approve my request."),
      ("Request for account statement", "Could you please send the account statement for ORDER-77821 by tomorrow?"),
      ("General information", "Hello team, sharing an update for your information. Please let me know if anything else is required.")
    ]
    for i in range(300):
        name = first_names[i % len(first_names)] + " " + ["Sharma","Nair","Verma","Reddy","Patel"][i % 5]
        subject, body = templates[i % len(templates)]
        body = f"Dear team, this is {name}. {body} Please respond to {name}."
        categories = DEFAULT_CATEGORIES
        cat, level, extracted, reasons, route, next_step = process_email(subject, body, categories)
        ref = re.search(r"\b(?:REF|TICKET|CASE|INV|ORDER)[-:# ]?[A-Z0-9-]{3,}\b", body, re.I)
        true_cat = ["Complaint","Payment","Technical Support","HR","Request","General"][i % 6]
        con.execute("""INSERT INTO emails(sender,subject,body,category,urgency,created_at,reference,labelled,true_category,thread_id,extracted,reasons,route,next_step)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
          (f"{name.lower().replace(' ','.')}@example.com", subject, body, cat, level,
           datetime(2026,12,1,9,0).isoformat(), ref.group(0) if ref else None, 1, true_cat,
           thread_for(subject, body), __import__("json").dumps(extracted), __import__("json").dumps(reasons), route, next_step))

class EmailIn(BaseModel):
    sender: str = "user@example.com"
    subject: str
    body: str
    true_category: Optional[str] = None

@app.on_event("startup")
def startup():
    init_db()

@app.get("/api/health")
def health(): return {"status":"ok", "service":"IntelliResolve AI"}

@app.get("/api/emails")
def list_emails(q: str = "", category: str = "", urgency_level: str = "", limit: int = 100, offset: int = 0):
    con = db()
    sql, args = "SELECT * FROM emails WHERE 1=1", []
    if q:
        sql += " AND (subject LIKE ? OR body LIKE ? OR sender LIKE ?)"; args += [f"%{q}%"]*3
    if category:
        sql += " AND category=?"; args.append(category)
    if urgency_level:
        sql += " AND urgency=?"; args.append(urgency_level)
    total = con.execute("SELECT COUNT(*) FROM ("+sql+")", args).fetchone()[0]
    rows = con.execute(sql+" ORDER BY id DESC LIMIT ? OFFSET ?", args+[min(limit,300),offset]).fetchall()
    con.close()
    return {"total":total, "items":[dict(r) for r in rows]}

@app.get("/api/emails/{email_id}")
def get_email(email_id: int):
    con=db(); row=con.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone(); con.close()
    if not row: raise HTTPException(404,"Email not found")
    return dict(row)

@app.post("/api/emails/analyze")
def analyze_email(data: EmailIn):
    con=db()
    categories=[r[0] for r in con.execute("SELECT name FROM categories").fetchall()]
    result=process_email(data.subject,data.body,categories)
    cat, level, extracted, reasons, route, next_step=result
    thread=thread_for(data.subject,data.body)
    cur=con.execute("""INSERT INTO emails(sender,subject,body,category,urgency,created_at,true_category,thread_id,extracted,reasons,route,next_step)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",(data.sender,data.subject,data.body,cat,level,datetime.now().isoformat(),data.true_category,thread,
      __import__("json").dumps(extracted),__import__("json").dumps(reasons),route,next_step))
    con.commit(); eid=cur.lastrowid; con.close()
    return {"id":eid,"category":cat,"urgency":level,"extracted":extracted,"reasons":reasons,"route":route,"next_step":next_step,"thread_id":thread}

@app.get("/api/categories")
def get_categories():
    con=db(); rows=con.execute("SELECT name FROM categories ORDER BY name").fetchall(); con.close()
    return {"categories":[r[0] for r in rows]}

class CategoryIn(BaseModel):
    name: str

@app.post("/api/categories")
def add_category(data: CategoryIn):
    name=data.name.strip()
    if not name: raise HTTPException(400,"Category name required")
    con=db()
    try: con.execute("INSERT INTO categories(name) VALUES(?)",(name,)); con.commit()
    except sqlite3.IntegrityError: raise HTTPException(409,"Category already exists")
    finally: con.close()
    return {"name":name}

@app.get("/api/emails/{email_id}/related")
def related(email_id:int):
    con=db(); row=con.execute("SELECT * FROM emails WHERE id=?",(email_id,)).fetchone()
    if not row: con.close(); raise HTTPException(404,"Email not found")
    rows=con.execute("SELECT * FROM emails WHERE id != ? AND thread_id=? ORDER BY id DESC",(email_id,row["thread_id"])).fetchall()
    con.close()
    return {"thread_id":row["thread_id"],"items":[dict(x) for x in rows]}

@app.get("/api/reports")
def reports():
    con=db()
    total=con.execute("SELECT COUNT(*) FROM emails").fetchone()[0]
    labelled=con.execute("SELECT COUNT(*) FROM emails WHERE true_category IS NOT NULL AND true_category != ''").fetchone()[0]
    correct=con.execute("SELECT COUNT(*) FROM emails WHERE true_category=category").fetchone()[0]
    accuracy=round(correct/labelled*100,2) if labelled else 0
    rows=con.execute("SELECT true_category,category,COUNT(*) n FROM emails WHERE true_category IS NOT NULL AND true_category != '' AND true_category != category GROUP BY true_category,category ORDER BY n DESC").fetchall()
    bycat=con.execute("SELECT category,COUNT(*) n FROM emails GROUP BY category ORDER BY n DESC").fetchall()
    byurg=con.execute("SELECT urgency,COUNT(*) n FROM emails GROUP BY urgency").fetchall()
    con.close()
    return {"total_emails":total,"labelled_emails":labelled,"correct_predictions":correct,"accuracy_percent":accuracy,
            "misclassifications":[dict(r) for r in rows],"category_counts":[dict(r) for r in bycat],"urgency_counts":[dict(r) for r in byurg]}

@app.post("/api/reports/label")
def label_email(data: dict):
    eid=data.get("email_id"); true_cat=data.get("true_category")
    con=db(); cur=con.execute("UPDATE emails SET true_category=?,labelled=1 WHERE id=?",(true_cat,eid)); con.commit(); con.close()
    if not cur.rowcount: raise HTTPException(404,"Email not found")
    return {"updated":True}
