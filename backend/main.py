import os
import re
import sys
import time
import asyncio
import hashlib
import uuid
from datetime import datetime, timedelta
import random
from dotenv import load_dotenv

# ─── Append ml directory to path for imports ─────
sys.path.append(os.path.join(os.path.dirname(__file__), "ml"))

# ─── Load .env BEFORE importing ai_engine so GEMINI_API_KEY is available ─────
load_dotenv()

from fastapi import FastAPI, UploadFile, File, Depends, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import sqlite3
import json

from database import init_db, DB_FILE
from ai_engine import (
    generate_adaptive_quiz,
    generate_course_pathway,
    generate_study_assistant,
    generate_study_mcqs,
    ask_pragya_assistant,
    _get_grounded_pragya_response,
    segment_document_topics,
    generate_topic_syllabus,
    generate_topic_content,
    _fallback_topic_notes,
    _fallback_topic_flashcards,
    _fallback_topic_quiz,
    get_llm_status,
)

# ═══════════════════════════════════════════════════════════════════════════════
# ─── Telemetry Ledger DB (pragya_ledger.db) ────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════════════

LEDGER_DB = os.path.join(os.path.dirname(__file__), "..", "pragya_ledger.db")

# ─── Frontend directory path (relative to backend/) ──────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.abspath(os.path.join(BASE_DIR, "..", "frontend"))

COMPETENCY_DOMAINS = [
    "Survey Methodology",
    "National Accounts & GDP",
    "Price Index Compilation",
    "Data Governance & Ethics",
    "Statistical Computing (R/Python)",
    "Sampling Theory",
    "Macro-Economic Indicators",
    "Data Visualization",
]

SEED_OFFICIALS = [
    {"name": "Ananya Sharma",     "cadre": "IAS",  "department": "MoSPI",    "designation": "Deputy Director",   "posting_state": "Delhi"},
    {"name": "Vikram Patel",      "cadre": "ISS",  "department": "CSO",      "designation": "Statistical Officer","posting_state": "Maharashtra"},
    {"name": "Priya Nair",        "cadre": "IES",  "department": "NSSO",     "designation": "Assistant Director", "posting_state": "Kerala"},
    {"name": "Rajesh Kumar Singh","cadre": "ISS",  "department": "DES",      "designation": "Senior Statistician","posting_state": "Uttar Pradesh"},
    {"name": "Meera Joshi",       "cadre": "IAS",  "department": "NITI Aayog","designation": "Joint Secretary",   "posting_state": "Delhi"},
]


def init_telemetry_db():
    """Create and seed the pragya_ledger.db telemetry database."""
    conn = sqlite3.connect(LEDGER_DB)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS officers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            cadre TEXT NOT NULL,
            department TEXT NOT NULL,
            designation TEXT NOT NULL,
            posting_state TEXT NOT NULL,
            enrolled_on TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS assessment_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            officer_id TEXT DEFAULT 'OFFICER_DEMO_001',
            official_id TEXT DEFAULT 'OFFICER_DEMO_001',
            competency_domain TEXT NOT NULL DEFAULT 'General',
            score_pct REAL NOT NULL DEFAULT 60.0,
            assessed_on TEXT NOT NULL DEFAULT (datetime('now')),
            status TEXT NOT NULL DEFAULT 'ADEQUATE',
            FOREIGN KEY (officer_id) REFERENCES officers(id)
        )
    """)

    # Safe migration check: add officer_id and official_id columns if pre-existing without them
    try:
        cur.execute("ALTER TABLE assessment_log ADD COLUMN officer_id TEXT DEFAULT 'OFFICER_DEMO_001';")
        conn.commit()
    except Exception:
        pass

    try:
        cur.execute("ALTER TABLE assessment_log ADD COLUMN official_id TEXT DEFAULT 'OFFICER_DEMO_001';")
        conn.commit()
    except Exception:
        pass

    # Synchronize officer_id and official_id in existing records
    try:
        cur.execute("UPDATE assessment_log SET officer_id = official_id WHERE (officer_id IS NULL OR officer_id = '') AND official_id IS NOT NULL;")
        cur.execute("UPDATE assessment_log SET official_id = officer_id WHERE (official_id IS NULL OR official_id = '') AND officer_id IS NOT NULL;")
        conn.commit()
    except Exception:
        pass

    # ─── Users table for authentication ────────────────────────────────────
    
    cur.execute('''
        CREATE TABLE IF NOT EXISTS officer_courses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            officer_id INTEGER NOT NULL,
            course_id TEXT NOT NULL,
            status TEXT DEFAULT 'Enrolled',
            progress_pct REAL DEFAULT 0.0,
            enrolled_on TEXT DEFAULT (datetime('now')),
            completed_on TEXT,
            FOREIGN KEY(officer_id) REFERENCES officers(id)
        )
    ''')

    cur.execute('''
        CREATE TABLE IF NOT EXISTS supervisory_interventions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            officer_id INTEGER NOT NULL,
            competency_domain TEXT NOT NULL,
            intervention_type TEXT,
            status TEXT DEFAULT 'Pending',
            assigned_on TEXT DEFAULT (datetime('now')),
            FOREIGN KEY(officer_id) REFERENCES officers(id)
        )
    ''')

    cur.execute('''
        CREATE TABLE IF NOT EXISTS document_knowledge_base (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            uploaded_by TEXT,
            uploaded_on TEXT DEFAULT (datetime('now'))
        )
    ''')

    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'officer',
            cadre TEXT DEFAULT 'General Cadre',
            department TEXT DEFAULT 'MoSPI',
            designation TEXT DEFAULT 'Statistical Officer',
            created_at TEXT DEFAULT (datetime('now'))
        )
    """)

    conn.commit()

    # ─── Seed only if empty ────────────────────────────────────────────────
    cur.execute("SELECT COUNT(*) FROM officers")
    if cur.fetchone()[0] == 0:
        _seed_telemetry_data(cur, conn)

    # ─── Seed demo auth accounts if empty ──────────────────────────────────
    cur.execute("SELECT COUNT(*) FROM users")
    if cur.fetchone()[0] == 0:
        _seed_demo_accounts(cur, conn)

    conn.close()


def _hash_password(password: str) -> str:
    """SHA-256 hash for lightweight password storage."""
    return hashlib.sha256(password.encode('utf-8')).hexdigest()


def _seed_demo_accounts(cur, conn):
    """Pre-seed demo officer and supervisor accounts for zero-latency evaluation."""
    demo_users = [
        {
            "username": "officer1",
            "password": "password123",
            "full_name": "Rajesh Kumar Singh",
            "role": "officer",
            "cadre": "SSS",
            "department": "Price & Cost of Living",
            "designation": "Senior Statistical Officer",
        },
        {
            "username": "supervisor1",
            "password": "admin123",
            "full_name": "Dr. Sunita Rao",
            "role": "supervisor",
            "cadre": "ISS",
            "department": "National Accounts Division",
            "designation": "Cadre Director / Section Head",
        },
    ]
    for u in demo_users:
        cur.execute(
            "INSERT OR IGNORE INTO users (username, password_hash, full_name, role, cadre, department, designation) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (u["username"], _hash_password(u["password"]), u["full_name"], u["role"], u["cadre"], u["department"], u["designation"])
        )
    conn.commit()


def _seed_telemetry_data(cur, conn):
    """Insert 5 civil servants + 18 historical assessment records."""
    random.seed(42)  # Deterministic for reproducibility
    base_date = datetime.now() - timedelta(days=90)

    officer_ids = []
    for off in SEED_OFFICIALS:
        enrolled = (base_date - timedelta(days=random.randint(10, 80))).strftime("%Y-%m-%d %H:%M:%S")
        cur.execute(
            "INSERT INTO officers (name, cadre, department, designation, posting_state, enrolled_on) VALUES (?, ?, ?, ?, ?, ?)",
            (off["name"], off["cadre"], off["department"], off["designation"], off["posting_state"], enrolled)
        )
        officer_ids.append(cur.lastrowid if cur.lastrowid else (len(officer_ids) + 1))

    # Generate 18 historical assessment records with deliberate DEFICITs
    assessment_records = [
        # Ananya Sharma (strong overall, one deficit)
        (officer_ids[0], "Survey Methodology",              82.0, -75),
        (officer_ids[0], "National Accounts & GDP",         91.0, -60),
        (officer_ids[0], "Data Governance & Ethics",        35.0, -45),  # DEFICIT
        (officer_ids[0], "Statistical Computing (R/Python)", 78.0, -30),

        # Vikram Patel (mixed, two deficits)
        (officer_ids[1], "Price Index Compilation",         28.0, -70),  # DEFICIT
        (officer_ids[1], "Sampling Theory",                 44.0, -55),
        (officer_ids[1], "Macro-Economic Indicators",       33.0, -40),  # DEFICIT
        (officer_ids[1], "Data Visualization",              67.0, -25),

        # Priya Nair (excellent performer)
        (officer_ids[2], "Survey Methodology",              95.0, -65),
        (officer_ids[2], "National Accounts & GDP",         88.0, -50),
        (officer_ids[2], "Statistical Computing (R/Python)", 92.0, -35),

        # Rajesh Kumar Singh (struggling, multiple deficits)
        (officer_ids[3], "Data Governance & Ethics",        22.0, -72),  # DEFICIT
        (officer_ids[3], "Price Index Compilation",         38.0, -58),  # DEFICIT
        (officer_ids[3], "Sampling Theory",                 19.0, -43),  # DEFICIT
        (officer_ids[3], "Data Visualization",              55.0, -28),

        # Meera Joshi (senior leadership, needs upskilling in tech)
        (officer_ids[4], "Survey Methodology",              75.0, -68),
        (officer_ids[4], "Statistical Computing (R/Python)", 31.0, -48),  # DEFICIT
        (officer_ids[4], "Macro-Economic Indicators",       85.0, -33),
    ]

    cur.execute("PRAGMA table_info(assessment_log)")
    log_cols = {row[1] for row in cur.fetchall()}

    for (oid, domain, score, day_offset) in assessment_records:
        assessed = (datetime.now() + timedelta(days=day_offset)).strftime("%Y-%m-%d %H:%M:%S")
        status = "DEFICIT" if score < 40.0 else ("PROFICIENT" if score >= 80.0 else "ADEQUATE")
        target_oid = str(oid) if oid is not None else "OFFICER_DEMO_001"

        if "official_id" in log_cols and "officer_id" in log_cols:
            cur.execute(
                "INSERT INTO assessment_log (officer_id, official_id, competency_domain, score_pct, assessed_on, status) VALUES (?, ?, ?, ?, ?, ?)",
                (target_oid, target_oid, domain, score, assessed, status)
            )
        elif "official_id" in log_cols:
            cur.execute(
                "INSERT INTO assessment_log (official_id, competency_domain, score_pct, assessed_on, status) VALUES (?, ?, ?, ?, ?)",
                (target_oid, domain, score, assessed, status)
            )
        else:
            cur.execute(
                "INSERT INTO assessment_log (officer_id, competency_domain, score_pct, assessed_on, status) VALUES (?, ?, ?, ?, ?)",
                (target_oid, domain, score, assessed, status)
            )

    conn.commit()


def get_telemetry_summary() -> Dict[str, Any]:
    """Aggregate telemetry data from pragya_ledger.db into dashboard-ready JSON."""
    conn = sqlite3.connect(LEDGER_DB)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Total enrolled
    cur.execute("SELECT COUNT(*) as cnt FROM officers")
    total_enrolled = cur.fetchone()["cnt"]

    # Total assessments
    cur.execute("SELECT COUNT(*) as cnt FROM assessment_log")
    total_assessments = cur.fetchone()["cnt"]

    # Average score
    cur.execute("SELECT COALESCE(AVG(score_pct), 0) as avg_score FROM assessment_log")
    avg_score = round(cur.fetchone()["avg_score"], 1)

    # Deficit count
    cur.execute("SELECT COUNT(*) as cnt FROM assessment_log WHERE status = 'DEFICIT'")
    deficit_count = cur.fetchone()["cnt"]

    # Proficient count
    cur.execute("SELECT COUNT(*) as cnt FROM assessment_log WHERE status = 'PROFICIENT'")
    proficient_count = cur.fetchone()["cnt"]

    # ─── Competency Heatmap: avg score per domain ──────────────────────────
    cur.execute("""
        SELECT competency_domain, 
               ROUND(AVG(score_pct), 1) as avg_score, 
               COUNT(*) as n_assessed,
               SUM(CASE WHEN status = 'DEFICIT' THEN 1 ELSE 0 END) as n_deficit
        FROM assessment_log 
        GROUP BY competency_domain
        ORDER BY avg_score ASC
    """)
    heatmap = [dict(r) for r in cur.fetchall()]

    # ─── Officer-level details ─────────────────────────────────────────────
    cur.execute("""
        SELECT o.id, o.name, o.cadre, o.department, o.designation, o.posting_state,
               ROUND(AVG(a.score_pct), 1) as avg_score,
               COUNT(a.id) as assessments_taken,
               SUM(CASE WHEN a.status = 'DEFICIT' THEN 1 ELSE 0 END) as deficit_areas
        FROM officers o
        LEFT JOIN assessment_log a ON o.id = a.officer_id
        GROUP BY o.id
        ORDER BY avg_score ASC
    """)
    officers = [dict(r) for r in cur.fetchall()]

    # ─── Intervention Ledger: deficit records needing action ───────────────
    cur.execute("""
        SELECT a.id, o.id as officer_id, o.name, o.department, o.cadre,
               a.competency_domain, a.score_pct, a.assessed_on, a.status,
               COALESCE((
                   SELECT si.status FROM supervisory_interventions si
                   WHERE si.officer_id = o.id AND si.competency_domain = a.competency_domain
                   ORDER BY si.id DESC LIMIT 1
               ), 'Pending') as intervention_status
        FROM assessment_log a
        JOIN officers o ON a.officer_id = o.id
        WHERE a.status = 'DEFICIT'
        ORDER BY a.score_pct ASC
    """)
    interventions = [dict(r) for r in cur.fetchall()]

    # ─── Department breakdown ──────────────────────────────────────────────
    cur.execute("""
        SELECT o.department,
               COUNT(DISTINCT o.id) as officer_count,
               ROUND(AVG(a.score_pct), 1) as dept_avg_score
        FROM officers o
        LEFT JOIN assessment_log a ON o.id = a.officer_id
        GROUP BY o.department
        ORDER BY dept_avg_score ASC
    """)
    departments = [dict(r) for r in cur.fetchall()]

    conn.close()

    return {
        "generated_at": datetime.now().isoformat(),
        "kpi": {
            "total_enrolled": total_enrolled,
            "total_assessments": total_assessments,
            "avg_competency_score": avg_score,
            "deficit_alerts": deficit_count,
            "proficient_count": proficient_count,
        },
        "competency_heatmap": heatmap,
        "officers": officers,
        "interventions": interventions,
        "departments": departments,
    }


# ═══════════════════════════════════════════════════════════════════════════════
# ─── FastAPI Application ──────────────────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════════════

app = FastAPI(title="Karmayogi Pragya API")


@app.middleware("http")
async def add_static_cache_headers(request: Request, call_next):
    """Prevent browsers from caching stale HTML/JS/CSS across Render deployments."""
    response = await call_next(request)
    path = request.url.path.lower()
    if path == "/" or path.endswith((".html", ".js", ".css")):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup_event():
    init_db()
    init_telemetry_db()


def get_db():
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


# ─── Pydantic models ──────────────────────────────────────────────────────────

class QuizAnswer(BaseModel):
    id: int
    selected: str

class SubmitDiagnosticRequest(BaseModel):
    topic: str
    skill_level: Optional[str] = "Beginner"
    weak_tags: Optional[List[str]] = []
    answers: Optional[List[QuizAnswer]] = []
    score: Optional[int] = None
    lang: Optional[str] = "en"
    officer_name: Optional[str] = None
    officer_id: Optional[Any] = None
    department: Optional[str] = None

class AssignInterventionRequest(BaseModel):
    officer_id: int
    competency_domain: str
    course_id: Optional[str] = None
    intervention_type: Optional[str] = "iGOT Remediation Track"

class StudyMCQRequest(BaseModel):
    course_title: Optional[str] = None
    topic: Optional[str] = None
    query: Optional[str] = ""
    pdf_text: Optional[str] = None
    text: Optional[str] = None
    document_text: Optional[str] = None
    language: Optional[str] = None
    lang: Optional[str] = None

class SyllabusRequest(BaseModel):
    topic: Optional[str] = None
    course_title: Optional[str] = None
    pdf_text: Optional[str] = ""
    language: Optional[str] = None
    lang: Optional[str] = None

class TopicContentRequest(BaseModel):
    course_title: Optional[str] = "Core Competency"
    topic_title: Optional[str] = "Topic Fundamentals"
    topic_index: Optional[int] = 1
    total_topics: Optional[int] = 6
    pdf_chunk: Optional[str] = ""
    language: Optional[str] = None
    lang: Optional[str] = None
    mode: Optional[str] = "all"

class PragyaQuery(BaseModel):
    course_title: str
    context_notes: str
    query: str
    language: Optional[str] = "en"

class AssessmentEntry(BaseModel):
    officer_id: int
    competency_domain: str
    score_pct: float

class RegisterRequest(BaseModel):
    username: str
    password: str
    full_name: str
    role: str = "officer"
    cadre: Optional[str] = "General Cadre"
    department: Optional[str] = "MoSPI"
    designation: Optional[str] = "Statistical Officer"

class LoginRequest(BaseModel):
    username: str
    password: str


# ═══════════════════════════════════════════════════════════════════════════════
# ─── AUTHENTICATION API ROUTES ────────────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════════════

# In-memory session store (lightweight, no JWT dependency)
_active_sessions: Dict[str, Dict[str, Any]] = {}


@app.post("/api/auth/register")
def register_user(req: RegisterRequest):
    """Register a new officer or supervisor account."""
    try:
        conn = sqlite3.connect(LEDGER_DB)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        # Check uniqueness
        cur.execute("SELECT id FROM users WHERE username = ?", (req.username,))
        if cur.fetchone():
            conn.close()
            raise HTTPException(status_code=409, detail="Username already exists")

        pw_hash = _hash_password(req.password)
        cur.execute(
            "INSERT INTO users (username, password_hash, full_name, role, cadre, department, designation) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (req.username, pw_hash, req.full_name, req.role, req.cadre or "General Cadre", req.department or "MoSPI", req.designation or "Statistical Officer")
        )
        user_id = cur.lastrowid

        # If officer role, also link to officers table for roster visibility
        if req.role == "officer":
            cur.execute(
                "INSERT INTO officers (name, cadre, department, designation, posting_state) VALUES (?, ?, ?, ?, ?)",
                (req.full_name, req.cadre or "General Cadre", req.department or "MoSPI", req.designation or "Statistical Officer", "Delhi")
            )

        conn.commit()
        conn.close()

        return {
            "success": True,
            "message": "User registered successfully",
            "user": {"id": user_id, "username": req.username, "full_name": req.full_name, "role": req.role}
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/auth/login")
def login_user(req: LoginRequest):
    """Authenticate and return session token + user metadata."""
    try:
        conn = sqlite3.connect(LEDGER_DB)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()

        cur.execute("SELECT * FROM users WHERE username = ?", (req.username,))
        row = cur.fetchone()
        conn.close()

        if not row:
            raise HTTPException(status_code=401, detail="Invalid credentials")

        user = dict(row)
        pw_hash = _hash_password(req.password)
        if user["password_hash"] != pw_hash:
            raise HTTPException(status_code=401, detail="Invalid credentials")

        # Generate session token
        token = f"pragya_{uuid.uuid4().hex[:24]}"
        user_payload = {
            "id": user["id"],
            "username": user["username"],
            "full_name": user["full_name"],
            "role": user["role"],
            "cadre": user["cadre"],
            "department": user["department"],
            "designation": user["designation"],
        }
        _active_sessions[token] = user_payload

        return {
            "success": True,
            "token": token,
            "user": user_payload
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/auth/me")
def get_current_user(token: str = ""):
    """Quick session verification returning current user metadata."""
    if token in _active_sessions:
        return {"success": True, "user": _active_sessions[token]}
    raise HTTPException(status_code=401, detail="Session expired or invalid")


# ═══════════════════════════════════════════════════════════════════════════════
# ─── TELEMETRY API ROUTES ─────────────────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════════════

@app.api_route("/health", methods=["GET", "HEAD"])
def root_health_check():
    """Ultra-lightweight liveness probe (<5ms) for Render & cron-job pings."""
    return {"status": "ok"}


@app.api_route("/api/health", methods=["GET", "HEAD"])
def health_check():
    """System health check endpoint."""
    return {
        "status": "healthy",
        "service": "Karmayogi Pragya API",
        "version": "2.0.0",
        "timestamp": datetime.now().isoformat(),
        "telemetry_db": os.path.exists(LEDGER_DB),
    }


@app.get("/api/llm-status")
def llm_status():
    """Return active in-memory circuit-breaker cooldown states for LLM providers (no secrets)."""
    return get_llm_status()


@app.get("/api/telemetry/summary")
def telemetry_summary():
    """
    Aggregated telemetry dashboard data.
    Returns KPIs, competency heatmap, officer details, and intervention ledger.
    """
    try:
        data = get_telemetry_summary()
        return data
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Telemetry aggregation failed: {str(e)}")


@app.post("/api/telemetry/log_assessment")
def log_assessment(entry: AssessmentEntry):
    """Log a new competency assessment result for an officer."""
    try:
        status = "DEFICIT" if entry.score_pct < 40.0 else ("PROFICIENT" if entry.score_pct >= 80.0 else "ADEQUATE")
        conn = sqlite3.connect(LEDGER_DB)
        cur = conn.cursor()
        cur.execute("PRAGMA table_info(assessment_log)")
        log_cols = {row[1] for row in cur.fetchall()}
        target_oid = str(entry.officer_id) if entry.officer_id is not None else "OFFICER_DEMO_001"

        if "official_id" in log_cols and "officer_id" in log_cols:
            cur.execute(
                "INSERT INTO assessment_log (officer_id, official_id, competency_domain, score_pct, status) VALUES (?, ?, ?, ?, ?)",
                (target_oid, target_oid, entry.competency_domain, entry.score_pct, status)
            )
        elif "official_id" in log_cols:
            cur.execute(
                "INSERT INTO assessment_log (official_id, competency_domain, score_pct, status) VALUES (?, ?, ?, ?)",
                (target_oid, entry.competency_domain, entry.score_pct, status)
            )
        else:
            cur.execute(
                "INSERT INTO assessment_log (officer_id, competency_domain, score_pct, status) VALUES (?, ?, ?, ?)",
                (target_oid, entry.competency_domain, entry.score_pct, status)
            )

        conn.commit()
        conn.close()
        return {"message": "Assessment logged", "status": status, "score": entry.score_pct}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/telemetry/assign_intervention")
def assign_intervention(req: AssignInterventionRequest):
    """Persist supervisor remediation dispatch into supervisory_interventions & officer_courses."""
    try:
        conn = sqlite3.connect(LEDGER_DB)
        cur = conn.cursor()

        cur.execute("SELECT id, name FROM officers WHERE id = ?", (req.officer_id,))
        officer = cur.fetchone()
        if not officer:
            conn.close()
            raise HTTPException(status_code=404, detail="Officer not found")

        course_id = req.course_id or f"igot_{re.sub(r'[^a-z0-9]+', '_', req.competency_domain.lower()).strip('_')}"

        cur.execute(
            """INSERT INTO supervisory_interventions
               (officer_id, competency_domain, intervention_type, status)
               VALUES (?, ?, ?, ?)""",
            (req.officer_id, req.competency_domain, req.intervention_type or "iGOT Remediation Track", "Assigned")
        )
        intervention_id = cur.lastrowid

        cur.execute(
            """INSERT INTO officer_courses (officer_id, course_id, status, progress_pct)
               VALUES (?, ?, ?, ?)""",
            (req.officer_id, course_id, "Assigned", 0.0)
        )

        conn.commit()
        conn.close()
        return {
            "success": True,
            "intervention_id": intervention_id,
            "officer_id": req.officer_id,
            "competency_domain": req.competency_domain,
            "course_id": course_id,
            "status": "Assigned",
            "message": f"Remediation track assigned for {officer[1]} in {req.competency_domain}"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/telemetry/officers")
def list_officers():
    """List all enrolled officers with summary stats."""
    conn = sqlite3.connect(LEDGER_DB)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("""
        SELECT o.*, 
               COALESCE(ROUND(AVG(a.score_pct), 1), 0) as avg_score,
               COUNT(a.id) as total_assessments
        FROM officers o
        LEFT JOIN assessment_log a ON o.id = a.officer_id
        GROUP BY o.id
    """)
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()
    return {"officers": rows}


# ═══════════════════════════════════════════════════════════════════════════════
# ─── EXISTING v1 ROUTES (unchanged) ──────────────────────────────────────────
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/api/v1/diagnostic")
def get_diagnostic(topic: str = "Computer Science & Python", lang: str = "en"):
    """Generate a 10-question adaptive quiz for any user-specified topic."""
    try:
        questions = generate_adaptive_quiz(topic, language=lang)
        return {"questions": questions}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/submit_diagnostic")
def submit_diagnostic(payload: SubmitDiagnosticRequest):
    """
    Accept quiz answers, derive score/level/gaps,
    then dynamically generate an authentic 3-step course pathway directly using Gemini.
    """
    try:
        percentage = payload.score if payload.score is not None else 60

        # Call generate_course_pathway directly from ai_engine.py with language support
        pathway = generate_course_pathway(
            topic=payload.topic,
            weak_tags=payload.weak_tags or [],
            skill_level=payload.skill_level or "Beginner",
            language=payload.lang or "en"
        )

        # Save session to karmayogi.db and sync aggregate telemetry to pragya_ledger.db
        user_key = str(payload.officer_id or payload.officer_name or "user_123")
        display_name = (payload.officer_name or "Learner").strip() or "Learner"
        try:
            conn = sqlite3.connect(DB_FILE)
            cursor = conn.cursor()
            cursor.execute(
                "INSERT OR REPLACE INTO users (id, name, target_topic, language, current_level) VALUES (?, ?, ?, ?, ?)",
                (user_key, display_name, payload.topic, payload.lang or "en", payload.skill_level or "Beginner")
            )
            for tag in (payload.weak_tags or []):
                cursor.execute(
                    "INSERT INTO competency_scores (user_id, competency_tag, score) VALUES (?, ?, ?)",
                    (user_key, tag, 0.0)
                )
            conn.commit()
            conn.close()
        except Exception as db_err:
            print(f"Warning: DB record save error: {db_err}")

        # Sync aggregate domain score to pragya_ledger.db so admin.html updates live
        try:
            l_conn = sqlite3.connect(LEDGER_DB)
            l_cur = l_conn.cursor()
            resolved_oid = None
            if payload.officer_id is not None and str(payload.officer_id).isdigit():
                l_cur.execute("SELECT id FROM officers WHERE id = ?", (int(payload.officer_id),))
                row = l_cur.fetchone()
                if row:
                    resolved_oid = row[0]
            if resolved_oid is None and payload.officer_name:
                l_cur.execute("SELECT id FROM officers WHERE LOWER(name) = LOWER(?)", (display_name,))
                row = l_cur.fetchone()
                if row:
                    resolved_oid = row[0]
                else:
                    l_cur.execute(
                        "INSERT INTO officers (name, cadre, department, designation, posting_state) VALUES (?, ?, ?, ?, ?)",
                        (display_name, "General Cadre", payload.department or "MoSPI", "Statistical Officer", "Delhi")
                    )
                    resolved_oid = l_cur.lastrowid

            if resolved_oid is not None:
                score_val = float(percentage)
                ledger_status = "DEFICIT" if score_val < 40.0 else ("PROFICIENT" if score_val >= 80.0 else "ADEQUATE")
                l_cur.execute("PRAGMA table_info(assessment_log)")
                log_cols = {r[1] for r in l_cur.fetchall()}
                target_oid = str(resolved_oid)
                if "official_id" in log_cols and "officer_id" in log_cols:
                    l_cur.execute(
                        "INSERT INTO assessment_log (officer_id, official_id, competency_domain, score_pct, status) VALUES (?, ?, ?, ?, ?)",
                        (target_oid, target_oid, payload.topic, score_val, ledger_status)
                    )
                elif "official_id" in log_cols:
                    l_cur.execute(
                        "INSERT INTO assessment_log (official_id, competency_domain, score_pct, status) VALUES (?, ?, ?, ?)",
                        (target_oid, payload.topic, score_val, ledger_status)
                    )
                else:
                    l_cur.execute(
                        "INSERT INTO assessment_log (officer_id, competency_domain, score_pct, status) VALUES (?, ?, ?, ?)",
                        (target_oid, payload.topic, score_val, ledger_status)
                    )
                l_conn.commit()
            l_conn.close()
        except Exception as ledger_err:
            print(f"Warning: Telemetry ledger sync error: {ledger_err}")

        return {
            "score": percentage,
            "skill_level": payload.skill_level,
            "weaknesses": payload.weak_tags,
            "pathway": pathway
        }
    except Exception as e:
        print(f"Error in submit_diagnostic: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/study_assistant")
def get_study_assistant(course_title: str, query: str = "", lang: str = "en"):
    """Return AI-generated study notes, practical examples, and MCQs."""
    try:
        material = generate_study_assistant(course_title, query, language=lang)
        return material
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/study_material")
def get_study_material(course_title: Optional[str] = None, course: Optional[str] = None, query: str = "", lang: str = "en"):
    """Alias for study material requested by Knowledge Hub and other views."""
    target_title = course_title or course or "General Subject"
    try:
        material = generate_study_assistant(target_title, query, language=lang)
        return material
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/study_material")
@app.post("/study_material")
def post_study_material(req: StudyMCQRequest):
    """Generate executive summary & notes grounded in uploaded document text."""
    target_title = req.course_title or req.topic or "General Subject"
    extracted_text = (req.pdf_text or req.text or req.document_text or "")[:6000]
    query_text = req.query or req.topic or ""
    language = req.language or req.lang or "en"
    try:
        material = generate_study_assistant(
            target_title,
            query=query_text,
            language=language,
            context_text=extracted_text,
        )
        return material
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/generate-quiz")
@app.post("/generate-quiz")
@app.post("/api/v1/generate_quiz")
@app.post("/generate_quiz")
@app.post("/api/v1/study_mcqs")
@app.post("/study_mcqs")
def generate_mcqs(req: StudyMCQRequest):
    """
    Generate 10 MCQs from a course title/topic and optional document/PDF text.
    Handles multiple aliases (/generate-quiz, /study_mcqs) and returns a complete response.
    """
    title = req.course_title or req.topic or "General Knowledge"
    extracted_text = req.pdf_text or req.text or req.document_text or ""
    language = req.language or req.lang or "en"
    try:
        mcqs = generate_study_mcqs(title, extracted_text, language=language)
        if not isinstance(mcqs, list):
            mcqs = []
        return {
            "status": "success",
            "course_title": title,
            "topic": title,
            "questions": mcqs,
            "mcqs": mcqs,
            "quiz": {
                "questions": mcqs,
                "total": len(mcqs)
            }
        }
    except Exception as e:
        print(f"[generate_mcqs endpoint error] {e}")
        try:
            fallback_mcqs = generate_study_mcqs(title, "", language=language)
            return {
                "status": "fallback",
                "course_title": title,
                "topic": title,
                "questions": fallback_mcqs,
                "mcqs": fallback_mcqs,
                "quiz": {
                    "questions": fallback_mcqs,
                    "total": len(fallback_mcqs)
                }
            }
        except Exception:
            return {
                "status": "error",
                "course_title": title,
                "topic": title,
                "questions": [],
                "mcqs": [],
                "quiz": {
                    "questions": [],
                    "total": 0
                }
            }


@app.post("/api/v1/pragya_chat")
@app.post("/pragya_chat")
def pragya_chat(req: PragyaQuery):
    """Pragya AI Real-Time Assistant chat endpoint."""
    try:
        res = ask_pragya_assistant(req.course_title, req.context_notes, req.query, language=req.language or "en")
        if isinstance(res, dict):
            ans = res.get("response") or res.get("reply") or ""
        else:
            ans = str(res)
        return {"response": ans, "reply": ans}
    except Exception as e:
        print(f"[pragya_chat endpoint error] {e}")
        try:
            is_hi = (req.language == "hi") or bool(re.search(r'[\u0900-\u097F]', req.query))
            fallback = _get_grounded_pragya_response(req.course_title, req.context_notes, req.query, is_hi)
            return {"response": fallback, "reply": fallback}
        except Exception:
            raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/igot/courses")
def get_courses(db: sqlite3.Connection = Depends(get_db)):
    cursor = db.cursor()
    cursor.execute("SELECT * FROM igot_courses")
    rows = cursor.fetchall()
    return [dict(row) for row in rows]


@app.get("/api/v1/igot/course/{course_id}")
def get_course(course_id: str, lang: str = "en", db: sqlite3.Connection = Depends(get_db)):
    cursor = db.cursor()
    cursor.execute("SELECT * FROM igot_courses WHERE id = ?", (course_id,))
    row = cursor.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Course not found")

    course_data = dict(row)
    course_data["syllabus"] = json.loads(course_data.get("syllabus_json", "[]"))

    title = (
        course_data["title_hi"]
        if lang == "hi" and course_data.get("title_hi")
        else course_data["title"]
    )
    first_module = course_data["syllabus"][0] if course_data["syllabus"] else "Introduction"

    study_materials = generate_study_assistant(title, first_module, language=lang)

    return {
        "course_id": course_data["id"],
        "title": title,
        "breakdown": course_data["syllabus"],
        "notes": study_materials.get("notes", ""),
        "practical_examples": study_materials.get("practical_examples", ""),
        "mcqs": study_materials.get("mcqs", []),
    }


@app.post("/api/v1/syllabus")
@app.post("/syllabus")
def create_syllabus(req: SyllabusRequest):
    """Generate 5-7 sequential syllabus topics for a course or PDF excerpt."""
    t0 = time.monotonic()
    target = (req.topic or req.course_title or "Core Competency Foundations").strip() or "Core Competency Foundations"
    language = req.language or req.lang or "en"
    print(f"[SYLLABUS] START course='{target}' lang={language} pdf_chars={len(req.pdf_text or '')}", flush=True)
    try:
        topics = generate_topic_syllabus(target, pdf_text=req.pdf_text or "", language=language)
        print(f"[SYLLABUS] DONE course='{target}' {time.monotonic() - t0:.2f}s topics={len(topics)}", flush=True)
        return {"status": "success", "course_title": target, "topics": topics}
    except Exception as e:
        print(f"[SYLLABUS] FALLBACK course='{target}' err={e}", flush=True)
        fallback_topics = segment_document_topics(req.pdf_text or "", target)
        print(f"[SYLLABUS] DONE course='{target}' {time.monotonic() - t0:.2f}s topics={len(fallback_topics)}", flush=True)
        return {"status": "fallback", "course_title": target, "topics": fallback_topics}


@app.post("/api/v1/topic_content")
@app.post("/topic_content")
def create_topic_content(req: TopicContentRequest):
    """Generate deep notes, 8 flashcards, and 5 MCQs for ONE focused topic."""
    t0 = time.monotonic()
    c_title = (req.course_title or "Core Competency").strip() or "Core Competency"
    t_title = (req.topic_title or "Topic Fundamentals").strip() or "Topic Fundamentals"
    t_idx = max(1, req.topic_index or 1)
    t_total = max(1, req.total_topics or 6)
    pdf_chunk = req.pdf_chunk or ""
    language = req.language or req.lang or "en"
    mode = req.mode or "all"
    print(f"[TOPIC] START course='{c_title}' topic='{t_title}' idx={t_idx}/{t_total} chunk_chars={len(pdf_chunk)}", flush=True)
    try:
        content = generate_topic_content(
            course_title=c_title,
            topic_title=t_title,
            topic_index=t_idx,
            total_topics=t_total,
            pdf_chunk=pdf_chunk,
            language=language,
            mode=mode,
        )
        print(f"[TOPIC] DONE topic='{t_title}' {time.monotonic() - t0:.2f}s notes_src={content.get('notes_source')}", flush=True)
        return content
    except Exception as e:
        print(f"[TOPIC] FALLBACK topic='{t_title}' err={e}", flush=True)
        fallback = {
            "course_title": c_title,
            "topic_title": t_title,
            "topic_index": t_idx,
            "total_topics": t_total,
            "mode": mode,
            "notes": _fallback_topic_notes(c_title, t_title, t_idx, t_total, pdf_chunk, language),
            "notes_source": "offline_fallback",
            "flashcards": _fallback_topic_flashcards(t_title, c_title, pdf_chunk, language),
            "quiz": _fallback_topic_quiz(t_title, c_title, language),
            "quiz_source": "offline_fallback",
        }
        print(f"[TOPIC] DONE topic='{t_title}' {time.monotonic() - t0:.2f}s notes_src=offline_fallback", flush=True)
        return fallback


def _extract_pdf_sync(content: bytes, filename: str) -> Dict[str, Any]:
    """Bounded synchronous PDF extraction executed in a worker thread."""
    import io

    text = ""
    page_count = 0
    pages_processed = 0
    truncated = False
    max_pages = 25
    max_chars = 15000
    max_seconds = 4.0
    start_time = time.monotonic()

    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(content))
        page_count = len(reader.pages)
        if page_count > max_pages:
            truncated = True
        pages_text = []
        total_chars = 0
        for page in reader.pages[:max_pages]:
            if (time.monotonic() - start_time) >= max_seconds:
                truncated = True
                break
            pages_processed += 1
            try:
                p_txt = (page.extract_text() or "").strip()
                if p_txt:
                    remaining = max_chars - total_chars
                    if remaining <= 0:
                        truncated = True
                        break
                    if len(p_txt) > remaining:
                        truncated = True
                    clipped = p_txt[:remaining]
                    pages_text.append(clipped)
                    total_chars += len(clipped)
                    if total_chars >= max_chars:
                        if pages_processed < page_count:
                            truncated = True
                        break
            except Exception:
                continue
        if pages_text:
            text = "\n\n".join(pages_text)[:max_chars]
    except Exception as e1:
        print(f"[UPLOAD] pypdf extraction failed for {filename}: {e1}", flush=True)

    if not text or len(text.strip()) < 30:
        text = (
            f"[Document '{filename}' uploaded successfully. Text extraction yielded minimal content. "
            f"The file may be image-based, scanned, or encrypted. A standard structural overview has been generated for your study.]"
        )

    topics = segment_document_topics(text, filename)
    return {
        "message": "Document parsed successfully",
        "filename": filename,
        "char_count": len(text),
        "page_count": page_count,
        "pages_processed": pages_processed,
        "truncated": truncated,
        "page_limit": max_pages,
        "char_limit": max_chars,
        "extracted_text": text,
        "extracted_text_full": text,
        "extracted_text_preview": text[:500] if text else "",
        "topics": topics,
    }


@app.post("/api/v1/upload_document")
@app.post("/upload_document")
async def upload_document(file: UploadFile = File(...)):
    """
    Fast bounded PDF parser (<= 25 pages, <= 15,000 chars, <= 4.0s wall-clock, max 20 MB upload)
    executed in a worker thread so Uvicorn's event loop never blocks.
    """
    t0 = time.monotonic()
    filename = file.filename or "unknown.pdf"
    max_pages = 25
    max_chars = 15000
    max_upload_bytes = 20 * 1024 * 1024

    chunks = []
    total_read = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > max_upload_bytes:
            raise HTTPException(status_code=413, detail="Uploaded PDF exceeds 20 MB size limit.")
        chunks.append(chunk)
    content = b"".join(chunks)

    print(f"[UPLOAD] START {filename} {len(content)} bytes", flush=True)

    if not content:
        empty_msg = f"[Uploaded file '{filename}' was empty.]"
        topics = segment_document_topics("", filename)
        print(f"[UPLOAD] DONE {filename} {time.monotonic() - t0:.2f}s char_count=0 topic_count={len(topics)}", flush=True)
        return {
            "message": "Empty file received",
            "filename": filename,
            "char_count": 0,
            "page_count": 0,
            "pages_processed": 0,
            "truncated": False,
            "page_limit": max_pages,
            "char_limit": max_chars,
            "extracted_text": empty_msg,
            "extracted_text_full": empty_msg,
            "extracted_text_preview": "",
            "topics": topics,
        }

    try:
        result = await asyncio.to_thread(_extract_pdf_sync, content, filename)
    except Exception as e:
        print(f"[UPLOAD] Critical error for {filename}: {e}", flush=True)
        fallback_text = f"[Document upload encountered an issue: {str(e)[:200]}. A fallback overview has been generated for your study.]"
        topics = segment_document_topics(fallback_text, filename)
        result = {
            "message": "Document parsed with fallback",
            "filename": filename,
            "char_count": len(fallback_text),
            "page_count": 0,
            "pages_processed": 0,
            "truncated": False,
            "page_limit": max_pages,
            "char_limit": max_chars,
            "extracted_text": fallback_text,
            "extracted_text_full": fallback_text,
            "extracted_text_preview": fallback_text[:500],
            "topics": topics,
        }

    print(
        f"[UPLOAD] DONE {filename} {time.monotonic() - t0:.2f}s "
        f"char_count={result['char_count']} topic_count={len(result['topics'])}",
        flush=True,
    )
    return result

# ═══════════════════════════════════════════════════════════════════════════════
# ─── STATIC FRONTEND SERVING (Single-Service Deployment) ──────────────────────
# ═══════════════════════════════════════════════════════════════════════════════
# IMPORTANT: These routes MUST be defined AFTER all /api/* routes.

@app.api_route("/", methods=["GET", "HEAD"])
def serve_root():
    """Serve login.html as the default landing page (supports GET and Render HEAD / probes)."""
    return FileResponse(os.path.join(FRONTEND_DIR, "login.html"), media_type="text/html")


@app.api_route("/favicon.ico", methods=["GET", "HEAD"])
def serve_favicon():
    """Serve site icon to eliminate browser /favicon.ico 404 noise."""
    logo_path = os.path.join(FRONTEND_DIR, "logo.png")
    if os.path.isfile(logo_path):
        return FileResponse(logo_path, media_type="image/png")
    return Response(status_code=204)


@app.get("/{page_name}.html")
def serve_html_page(page_name: str):
    """Serve any frontend HTML page by name (e.g., /dashboard.html)."""
    safe_name = os.path.basename(page_name)
    filepath = os.path.join(FRONTEND_DIR, f"{safe_name}.html")
    if os.path.isfile(filepath):
        return FileResponse(filepath, media_type="text/html")
    # Fall back to login page for unknown routes
    return FileResponse(os.path.join(FRONTEND_DIR, "login.html"), media_type="text/html")


# Mount static assets (CSS, JS, images) — must be LAST to avoid overriding API routes
if os.path.isdir(FRONTEND_DIR):
    app.mount("/", StaticFiles(directory=FRONTEND_DIR), name="frontend-static")

# run: python -m uvicorn main:app --reload --port 8000

