import hashlib
import secrets
import smtplib
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from email.message import EmailMessage
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core import create_token, current_user, encrypt, get_db, hash_password, settings, verify_password
from app.models import Goal, GoalInsight, ImportJob, Insight, Period, Transaction, User
from app.services import create_goal_insight, create_insight, get_or_create_category, parse_date_value, read_annual_spreadsheet, read_spreadsheet

app = FastAPI(title="Ayo Finanças", version="1.0.0")
frontend = Path(__file__).parent.parent / "frontend"
app.mount("/assets", StaticFiles(directory=frontend), name="assets")

class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)

class TransactionPatch(BaseModel):
    amount: Decimal | None = Field(default=None, ge=0)
    is_paid: bool | None = None
    description: str | None = Field(default=None, min_length=1, max_length=255)
    section: str | None = Field(default=None, min_length=1, max_length=120)
    entry_type: str | None = Field(default=None, pattern="^(income|expense)$")

class TransactionCreate(BaseModel):
    description: str = Field(min_length=1, max_length=255)
    amount: Decimal = Field(ge=0)
    section: str = Field(min_length=1, max_length=120)
    entry_type: str = Field(pattern="^(income|expense)$")

class GroqKey(BaseModel):
    api_key: str = Field(min_length=10)

class AiConfig(BaseModel):
    provider: str = Field(pattern="^(groq|openai|gemini)$")
    model: str = Field(min_length=1, max_length=100)
    api_key: str = Field(min_length=10)

def test_ai_config(config: AiConfig):
    import httpx
    if config.provider in ("groq", "openai"):
        url = "https://api.groq.com/openai/v1/chat/completions" if config.provider == "groq" else "https://api.openai.com/v1/chat/completions"
        response = httpx.post(url, headers={"Authorization": f"Bearer {config.api_key}"}, json={"model": config.model, "messages": [{"role":"user","content":"Responda somente OK"}], "max_tokens": 5}, timeout=25)
    else:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.model}:generateContent"
        response = httpx.post(url, headers={"x-goog-api-key": config.api_key}, json={"contents":[{"parts":[{"text":"Responda somente OK"}]}]}, timeout=25)
    if response.status_code >= 400: raise HTTPException(422, f"Teste falhou: {config.provider} respondeu HTTP {response.status_code}.")
    return True

class ForgotPassword(BaseModel):
    email: EmailStr

class FeedbackCreate(BaseModel):
    message: str = Field(min_length=3, max_length=1000)

class ResetPassword(BaseModel):
    email: EmailStr
    token: str = Field(min_length=20)
    password: str = Field(min_length=8, max_length=72)

class GoalCreate(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    target_amount: Decimal = Field(gt=0)
    current_amount: Decimal = Field(default=Decimal("0"), ge=0)
    target_date: str | None = None

class GoalPatch(BaseModel):
    current_amount: Decimal | None = Field(default=None, ge=0)
    status: str | None = Field(default=None, pattern="^(active|completed)$")

def send_password_reset(email: str, token: str):
    config = settings()
    if not config.smtp_host or not config.smtp_from:
        return False
    reset_url = f"{config.app_base_url.rstrip('/')}/reset-password?email={email}&token={token}"
    message = EmailMessage()
    message["Subject"] = "Redefina sua senha do Livro-caixa"
    message["From"] = config.smtp_from
    message["To"] = email
    message.set_content(f"Recebemos um pedido para redefinir sua senha. Use este link em até uma hora:\n\n{reset_url}\n\nSe não foi você, ignore este e-mail.")
    with smtplib.SMTP(config.smtp_host, config.smtp_port, timeout=20) as smtp:
        smtp.starttls()
        if config.smtp_username:
            smtp.login(config.smtp_username, config.smtp_password or "")
        smtp.send_message(message)
    return True

def tx_out(tx: Transaction, db: Session = None):
    section_name = tx.section.name if tx.section else "Outros"
    category_name = tx.category.name if tx.category else "Sem categoria"
    if not tx.section and tx.section_id and db:
        from app.models import Section
        s = db.get(Section, tx.section_id)
        if s: section_name = s.name
    if not tx.category and tx.category_id and db:
        from app.models import Category
        c = db.get(Category, tx.category_id)
        if c: category_name = c.name
    return {"id": tx.id, "description": tx.description, "amount": str(tx.amount), "entry_type": tx.entry_type, "is_paid": tx.is_paid, "due_date": tx.due_date.isoformat() if tx.due_date else None, "section": section_name, "category": category_name}

@app.post("/api/auth/register")
def register(body: Credentials, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "Este e-mail já está cadastrado.")
    user = User(email=body.email.lower(), password_hash=hash_password(body.password)); db.add(user); db.commit(); db.refresh(user)
    return {"access_token": create_token(user.id), "user": {"email": user.email}}

@app.post("/api/auth/login")
def login(body: Credentials, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "E-mail ou senha inválidos.")
    return {"access_token": create_token(user.id), "user": {"email": user.email, "has_groq_key": bool(user.groq_api_key_encrypted)}}

@app.post("/api/auth/forgot-password")
def forgot_password(body: ForgotPassword, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user:
        token = secrets.token_urlsafe(32)
        user.password_reset_hash = hashlib.sha256(token.encode()).hexdigest()
        user.password_reset_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        db.commit()
        try:
            send_password_reset(user.email, token)
        except Exception:
            # Do not expose account details or SMTP configuration to a public caller.
            pass
    return {"message": "Se este e-mail estiver cadastrado, você receberá um link de recuperação."}

@app.post("/api/auth/reset-password")
def reset_password(body: ResetPassword, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    token_hash = hashlib.sha256(body.token.encode()).hexdigest()
    if not user or not user.password_reset_hash or not secrets.compare_digest(user.password_reset_hash, token_hash) or not user.password_reset_expires_at or user.password_reset_expires_at < datetime.now(timezone.utc):
        raise HTTPException(400, "Este link é inválido ou expirou.")
    user.password_hash = hash_password(body.password)
    user.password_reset_hash = None
    user.password_reset_expires_at = None
    db.commit()
    return {"message": "Senha alterada. Agora você já pode entrar."}

@app.get("/api/me")
def me(user: User = Depends(current_user)):
    return {"email": user.email, "has_groq_key": bool(user.groq_api_key_encrypted)}

@app.put("/api/settings/groq-key")
def set_groq_key(body: GroqKey, db: Session = Depends(get_db), user: User = Depends(current_user)):
    user.groq_api_key_encrypted = encrypt(body.api_key.strip()); db.commit()
    return {"configured": True}

@app.post("/api/settings/ai/test")
def test_ai(body: AiConfig, user: User = Depends(current_user)):
    test_ai_config(body)
    return {"valid": True, "message": "Chave e modelo testados com sucesso."}

@app.put("/api/settings/ai")
def set_ai(body: AiConfig, db: Session = Depends(get_db), user: User = Depends(current_user)):
    test_ai_config(body)
    user.groq_api_key_encrypted = encrypt(body.api_key)
    user.ai_provider, user.ai_model = body.provider, body.model
    db.commit()
    return {"configured": True}

@app.get("/api/periods")
def list_periods(db: Session = Depends(get_db), user: User = Depends(current_user)):
    # Existing accounts created before the annual importer may have only April onward.
    # Complete every discovered year with Jan-Dec so the calendar never has gaps.
    years = {year for year, in db.execute(select(Period.year).where(Period.user_id == user.id).distinct())}
    created = False
    for year in years:
        present = {month for month, in db.execute(select(Period.month).where(Period.user_id == user.id, Period.year == year))}
        for month in range(1, 13):
            if month not in present:
                db.add(Period(user_id=user.id, year=year, month=month))
                created = True
    if created:
        db.commit()
    periods = db.scalars(select(Period).where(Period.user_id == user.id).order_by(Period.year.desc(), Period.month.desc())).all()
    return [{"id": p.id, "year": p.year, "month": p.month, "label": p.label or f"{p.month:02d}/{p.year}"} for p in periods]

def goal_out(goal: Goal):
    return {"id": goal.id, "title": goal.title, "target_amount": str(goal.target_amount), "current_amount": str(goal.current_amount), "target_date": goal.target_date.isoformat() if goal.target_date else None, "status": goal.status}

@app.get("/api/goals")
def list_goals(db: Session = Depends(get_db), user: User = Depends(current_user)):
    return [goal_out(goal) for goal in db.scalars(select(Goal).where(Goal.user_id == user.id).order_by(Goal.created_at.desc())).all()]

@app.post("/api/goals")
def create_goal(body: GoalCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    date_value = datetime.fromisoformat(body.target_date).date() if body.target_date else None
    goal = Goal(user_id=user.id, title=body.title.strip(), target_amount=body.target_amount, current_amount=body.current_amount, target_date=date_value)
    db.add(goal); db.commit(); db.refresh(goal); return goal_out(goal)

@app.patch("/api/goals/{goal_id}")
def update_goal(goal_id: int, body: GoalPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    goal = db.scalar(select(Goal).where(Goal.id == goal_id, Goal.user_id == user.id))
    if not goal: raise HTTPException(404, "Meta não encontrada.")
    if body.current_amount is not None: goal.current_amount = body.current_amount
    if body.status is not None: goal.status = body.status
    db.commit(); db.refresh(goal); return goal_out(goal)

@app.delete("/api/goals/{goal_id}")
def delete_goal(goal_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    goal = db.scalar(select(Goal).where(Goal.id == goal_id, Goal.user_id == user.id))
    if not goal: raise HTTPException(404, "Meta não encontrada.")
    db.delete(goal); db.commit(); return {"deleted": True}

@app.post("/api/goals/{goal_id}/analysis")
def analyze_goal(goal_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    goal = db.scalar(select(Goal).where(Goal.id == goal_id, Goal.user_id == user.id))
    if not goal: raise HTTPException(404, "Meta não encontrada.")
    insight = create_goal_insight(db, user, goal)
    return {"status": insight.status, "content": insight.content}

@app.get("/api/goals/{goal_id}/analysis")
def goal_analysis(goal_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    item = db.scalar(select(GoalInsight).where(GoalInsight.goal_id == goal_id, GoalInsight.user_id == user.id).order_by(GoalInsight.created_at.desc()))
    return {"content": item.content if item else None, "status": item.status if item else None}

@app.get("/api/periods/{period_id}")
def get_period(period_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    period = db.scalar(select(Period).where(Period.id == period_id, Period.user_id == user.id))
    if not period: raise HTTPException(404, "Mês não encontrado.")
    txs = db.scalars(
        select(Transaction)
        .options(joinedload(Transaction.section), joinedload(Transaction.category))
        .where(Transaction.period_id == period.id, Transaction.user_id == user.id)
        .order_by(Transaction.id)
    ).all()
    return {"id": period.id, "year": period.year, "month": period.month, "transactions": [tx_out(t, db) for t in txs]}

@app.patch("/api/transactions/{transaction_id}")
def update_transaction(transaction_id: int, body: TransactionPatch, db: Session = Depends(get_db), user: User = Depends(current_user)):
    tx = db.scalar(select(Transaction).where(Transaction.id == transaction_id, Transaction.user_id == user.id))
    if not tx: raise HTTPException(404, "Lançamento não encontrado.")
    if body.amount is not None: tx.amount = body.amount
    if body.is_paid is not None: tx.is_paid = body.is_paid
    if body.description is not None: tx.description = body.description.strip()
    if body.entry_type is not None: tx.entry_type = body.entry_type
    if body.section is not None:
        section, category = get_or_create_category(db, user.id, body.section.strip(), body.section.strip())
        tx.section_id, tx.category_id = section.id, category.id
    db.commit(); db.refresh(tx)
    return tx_out(tx, db)

@app.post("/api/periods/{period_id}/transactions")
def create_transaction(period_id: int, body: TransactionCreate, db: Session = Depends(get_db), user: User = Depends(current_user)):
    period = db.scalar(select(Period).where(Period.id == period_id, Period.user_id == user.id))
    if not period: raise HTTPException(404, "Mês não encontrado.")
    section, category = get_or_create_category(db, user.id, body.section.strip(), body.section.strip())
    tx = Transaction(user_id=user.id, period_id=period.id, section_id=section.id, category_id=category.id, description=body.description.strip(), amount=body.amount, entry_type=body.entry_type)
    db.add(tx); db.commit(); db.refresh(tx)
    return tx_out(tx, db)

@app.delete("/api/transactions/{transaction_id}")
def delete_transaction(transaction_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    tx = db.scalar(select(Transaction).where(Transaction.id == transaction_id, Transaction.user_id == user.id))
    if not tx: raise HTTPException(404, "Lançamento não encontrado.")
    db.delete(tx); db.commit()
    return {"deleted": True}

@app.post("/api/imports")
async def import_file(year: int, month: int, file: UploadFile = File(...), background_tasks: BackgroundTasks = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    if month not in range(1, 13) or not file.filename or not file.filename.lower().endswith((".xlsx", ".csv")):
        raise HTTPException(422, "Envie um arquivo .xlsx ou .csv e um mês válido.")
    content = await file.read(); rows_by_month = read_annual_spreadsheet(file.filename, content)
    if not rows_by_month: raise HTTPException(422, "Não encontrei lançamentos. Verifique os cabeçalhos da planilha.")
    is_first = not db.scalar(select(Period.id).where(Period.user_id == user.id))
    # The annual workbook always exposes January through December. Create the empty
    # periods too, so the dashboard can retain its calendar order before data exists.
    all_periods = {}
    for calendar_month in range(1, 13):
        existing = db.scalar(select(Period).where(Period.user_id == user.id, Period.year == year, Period.month == calendar_month))
        if not existing:
            existing = Period(user_id=user.id, year=year, month=calendar_month)
            db.add(existing); db.flush()
        all_periods[calendar_month] = existing
    selected_period = None
    total_rows = 0
    for imported_month, rows in rows_by_month.items():
        period = all_periods[imported_month]
        db.query(Transaction).filter(Transaction.user_id == user.id, Transaction.period_id == period.id).delete()
        if imported_month == month:
            selected_period = period
        for row in rows:
            section, category = get_or_create_category(db, user.id, row["section"], row["category"])
            due = parse_date_value(row.get("due_date"))
            db.add(Transaction(user_id=user.id, period_id=period.id, section_id=section.id, category_id=category.id, description=row["description"], amount=row["amount"], entry_type=row.get("entry_type", "expense"), due_date=due))
        total_rows += len(rows)
    db.add(ImportJob(user_id=user.id, filename=file.filename, file_hash=hashlib.sha256(content).hexdigest(), rows_imported=total_rows))
    db.commit(); db.refresh(period)
    if is_first and user.groq_api_key_encrypted:
        background_tasks.add_task(_background_insight, user.id, (selected_period or period).id)
    return {"period_id": (selected_period or period).id, "rows_imported": total_rows, "months_imported": sorted(rows_by_month), "first_analysis_started": bool(is_first and user.groq_api_key_encrypted)}

def _background_insight(user_id: int, period_id: int):
    from app.core import SessionLocal
    with SessionLocal() as db:
        user = db.get(User, user_id)
        if user: create_insight(db, user, period_id)

@app.post("/api/insights")
def analyze(period_id: int | None = None, background_tasks: BackgroundTasks = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    # A manual request returns its actual outcome, avoiding a silent background failure.
    insight = create_insight(db, user, period_id)
    return {"id": insight.id, "status": insight.status, "content": insight.content}

@app.get("/api/insights")
def insights(period_id: int | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    query = select(Insight).where(Insight.user_id == user.id)
    if period_id is not None:
        query = query.where(Insight.period_id == period_id)
    rows = db.scalars(query.order_by(Insight.created_at.desc()).limit(10)).all()
    return [{"id": x.id, "content": x.content, "status": x.status, "created_at": x.created_at} for x in rows]

@app.post("/api/feedback")
def submit_feedback(body: FeedbackCreate, user: User = Depends(current_user)):
    import logging
    logger = logging.getLogger(__name__)
    logger.info("Feedback recebido de %s (User ID %s): %s", user.email, user.id, body.message)
    return {"message": "Sua sugestão foi enviada com sucesso! Obrigado pelo feedback."}

@app.get("/")
def index(): return FileResponse(frontend / "login.html")

@app.get("/dashboard")
def dashboard(): return FileResponse(frontend / "dashboard.html")

@app.get("/reset-password")
def reset_page(): return FileResponse(frontend / "reset-password.html")

@app.get("/metas")
def goals_page(): return FileResponse(frontend / "goals.html")
