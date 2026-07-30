import csv, hashlib, io, re, unicodedata, logging
from datetime import date
from decimal import Decimal, InvalidOperation

import httpx
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import decrypt, settings
from app.models import Category, Goal, GoalInsight, Insight, Section, Transaction

logger = logging.getLogger(__name__)


def parse_brl(value) -> Decimal:
    if value is None or value == "": return Decimal("0")
    if isinstance(value, (int, float, Decimal)): return Decimal(str(value))
    text = str(value).replace("R$", "").replace("\xa0", "").strip()
    text = re.sub(r"[^0-9,.-]", "", text)
    if "," in text: text = text.replace(".", "").replace(",", ".")
    try: return Decimal(text)
    except InvalidOperation: return Decimal("0")


MONTHS = ("JANEIRO", "FEVEREIRO", "MARCO", "ABRIL", "MAIO", "JUNHO", "JULHO", "AGOSTO", "SETEMBRO", "OUTUBRO", "NOVEMBRO", "DEZEMBRO")


def normalized_text(value) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(char for char in value if not unicodedata.combining(char)).upper().strip()


def parse_monthly_matrix(raw_rows: list[list], month: int) -> list[dict]:
    """Parse the family workbook: section/item on rows and JAN...DEZ on columns."""
    header = [normalized_text(cell) for cell in raw_rows[0]]
    requested_month = MONTHS[month - 1]
    if requested_month not in header:
        return []
    month_column = header.index(requested_month)
    result: list[dict] = []
    current_section = "Outros"
    current_type = "expense"
    # These rows are annual calculated summaries, never individual transactions.
    summary_rows = {"ENTRADA", "SAIDA", "TOTAL", "SALDO", "RESULTADO"}
    income_sections = {"SALARIO", "SALARIOS", "RECEITA", "RECEITAS", "RENDA", "RENDAS", "ENTRADA"}
    expense_sections = {"CUSTO", "CUSTOS", "GASTO", "GASTOS", "DESPESA", "DESPESAS", "SAIDA"}

    for row in raw_rows[1:]:
        section_cell = str(row[0] if len(row) > 0 and row[0] is not None else "").strip()
        item = str(row[1] if len(row) > 1 and row[1] is not None else "").strip()
        section_key = normalized_text(section_cell)
        item_key = normalized_text(item)

        if section_key in summary_rows:
            # Summary lines are formulas, but they mark the phase of the workbook.
            if section_key == "ENTRADA":
                current_type = "income"
            elif section_key == "SAIDA":
                current_type = "expense"
            continue
        if section_cell:
            current_section = section_cell
            # Preserve the current phase for a sub-section such as "Formações".
            # It switches only when a clear income/expense section appears.
            if any(word in section_key for word in income_sections):
                current_type = "income"
            elif any(word in section_key for word in expense_sections):
                current_type = "expense"
        # In this workbook the calculated TOTAL is in the item (second) column.
        # It must not become a transaction, otherwise every category is counted twice.
        if not item or item_key in summary_rows or month_column >= len(row):
            continue
        amount = parse_brl(row[month_column])
        if amount == 0:
            continue
        result.append({
            "description": item,
            "amount": abs(amount),
            "section": current_section,
            "category": current_section,
            "entry_type": current_type,
            "due_date": None,
        })
    return result


def read_spreadsheet(filename: str, content: bytes, month: int | None = None) -> list[dict]:
    """Adapter layer: replace header aliases below with the exact parser.py mapping if needed."""
    if filename.lower().endswith(".csv"):
        # Excel exports in Brazilian Windows installations are commonly ANSI/Windows-1252,
        # while Excel Online often uses UTF-8. Try both without making users convert files.
        text = None
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise ValueError("Não foi possível ler a codificação deste CSV.")
        # Brazilian Excel normally uses semicolon as separator; accept comma too.
        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=";,")
        except csv.Error:
            dialect = csv.excel
            dialect.delimiter = ";" if sample.count(";") > sample.count(",") else ","
        raw_rows = list(csv.reader(io.StringIO(text), dialect=dialect))
    else:
        sheet = load_workbook(io.BytesIO(content), data_only=True).active
        raw_rows = [list(row) for row in sheet.values]
    if not raw_rows:
        return []

    # Specific layout: categories are rows; calendar months are columns.
    header = [normalized_text(cell) for cell in raw_rows[0]]
    requested_month = MONTHS[(month or 1) - 1]
    if requested_month in header:
        return parse_monthly_matrix(raw_rows, month or 1)

    headers = [str(x or "").strip() for x in raw_rows[0]]
    rows = [dict(zip(headers, row)) for row in raw_rows[1:]]
    normalized = []
    aliases = {"description": ["descrição", "descricao", "lançamento", "lancamento", "item"], "amount": ["valor", "valor (r$)", "valor r$"], "section": ["seção", "secao", "grupo"], "category": ["categoria"], "due_date": ["vencimento", "data"]}
    for row in rows:
        lower = {str(k).strip().lower(): v for k, v in row.items()}
        get = lambda key: next((lower[a] for a in aliases[key] if a in lower), None)
        description, amount = get("description"), get("amount")
        if description and amount is not None:
            normalized.append({"description": str(description).strip(), "amount": parse_brl(amount), "section": str(get("section") or "Outros").strip(), "category": str(get("category") or "Sem categoria").strip(), "entry_type": "expense", "due_date": get("due_date")})
    return normalized


def read_annual_spreadsheet(filename: str, content: bytes) -> dict[int, list[dict]]:
    """Return one set of records per populated month of the annual matrix."""
    months: dict[int, list[dict]] = {}
    for month in range(1, 13):
        rows = read_spreadsheet(filename, content, month)
        if rows:
            months[month] = rows
    return months


def get_or_create_category(db: Session, user_id: int, section_name: str, category_name: str):
    section = db.scalar(select(Section).where(Section.user_id == user_id, Section.name == section_name))
    if not section:
        section = Section(user_id=user_id, name=section_name); db.add(section); db.flush()
    category = db.scalar(select(Category).where(Category.user_id == user_id, Category.section_id == section.id, Category.name == category_name))
    if not category:
        category = Category(user_id=user_id, section_id=section.id, name=category_name); db.add(category); db.flush()
    return section, category


def parse_date_value(val) -> date | None:
    if not val:
        return None
    if isinstance(val, date) and not isinstance(val, datetime):
        return val
    if isinstance(val, datetime):
        return val.date()
    val_str = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(val_str, fmt).date()
        except ValueError:
            continue
    return None


def call_ai_api(user, system_prompt: str, user_prompt: str) -> str:
    if not user.groq_api_key_encrypted:
        raise ValueError("Chave de API não configurada.")
    api_key = decrypt(user.groq_api_key_encrypted)
    provider = (getattr(user, "ai_provider", None) or "groq").lower()
    model = getattr(user, "ai_model", None) or settings().groq_model

    if provider == "groq" and (not model or "gpt-oss" in model or model == "openai/gpt-oss-20b"):
        model = "llama-3.1-8b-instant"

    if provider in ("groq", "openai"):
        url = "https://api.groq.com/openai/v1/chat/completions" if provider == "groq" else "https://api.openai.com/v1/chat/completions"
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            "temperature": 0.3,
            "max_tokens": 700
        }
        response = httpx.post(url, headers={"Authorization": f"Bearer {api_key}"}, json=payload, timeout=45)
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"]
    elif provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [
                {
                    "parts": [{"text": f"{system_prompt}\n\n{user_prompt}"}]
                }
            ]
        }
        response = httpx.post(url, headers={"x-goog-api-key": api_key}, json=payload, timeout=45)
        response.raise_for_status()
        candidates = response.json().get("candidates", [])
        if candidates and "content" in candidates[0]:
            parts = candidates[0]["content"].get("parts", [])
            if parts:
                return parts[0].get("text", "")
        raise ValueError("Resposta vazia da API do Gemini.")
    else:
        raise ValueError(f"Provedor de IA desconhecido: {provider}")


def create_insight(db: Session, user, period_id: int | None = None) -> Insight:
    model_name = getattr(user, "ai_model", None) or settings().groq_model
    insight = Insight(user_id=user.id, period_id=period_id, model=model_name, status="pending")
    db.add(insight); db.commit(); db.refresh(insight)
    if not user.groq_api_key_encrypted:
        insight.status = "skipped"; insight.content = "Configure sua chave de IA para receber análises."; db.commit(); return insight
    rows = db.execute(select(Transaction.description, Transaction.amount, Transaction.is_paid, Transaction.period_id).where(Transaction.user_id == user.id).order_by(Transaction.period_id)).all()
    history = "\n".join(f"{r.period_id}: {r.description} — R$ {r.amount} ({'pago' if r.is_paid else 'pendente'})" for r in rows)
    sys_prompt = "Você é um analista financeiro familiar brasileiro. Analise gastos somente em relação à renda, ao percentual do orçamento e ao histórico desta própria família. Nunca declare que um preço absoluto é caro ou barato com base em referência externa; por exemplo, não critique aluguel sem comparar com entradas e meses anteriores. Diferencie receitas de despesas, aponte tendências, recorrências e riscos de caixa. Seja prático, respeitoso e breve. Não invente dados."
    usr_prompt = f"Analise todo o histórico a seguir e dê no máximo 3 insights úteis em português. Para cada insight, cite os números ou a comparação histórica que sustentam a conclusão.\n{history}"
    try:
        insight.content = call_ai_api(user, sys_prompt, usr_prompt)
        insight.status = "completed"
    except httpx.HTTPStatusError as error:
        logger.warning("AI provider rejected analysis for user %s with HTTP %s", user.id, error.response.status_code)
        insight.status = "failed"
        if error.response.status_code == 429:
            insight.content = "Limite de requisições/cota excedido (HTTP 429 - Rate Limit). Aguarde alguns instantes ou verifique os limites de uso na sua conta do provedor de IA."
        else:
            insight.content = f"O provedor de IA recusou a análise (HTTP {error.response.status_code}). Confira se a chave está ativa e tem permissão para usar o modelo configurado."
    except Exception as error:
        logger.exception("Could not generate AI analysis for user %s", user.id)
        insight.status = "failed"; insight.content = f"Não foi possível conectar ao provedor de IA para concluir a análise: {str(error)}"
    db.commit(); return insight


def create_goal_insight(db: Session, user, goal: Goal) -> GoalInsight:
    insight = GoalInsight(user_id=user.id, goal_id=goal.id, status="pending")
    db.add(insight); db.commit(); db.refresh(insight)
    if not user.groq_api_key_encrypted:
        insight.status = "skipped"; insight.content = "Configure sua chave de IA para receber orientação sobre esta meta."; db.commit(); return insight
    rows = db.execute(select(Transaction.amount, Transaction.entry_type, Transaction.is_paid, Transaction.description, Transaction.period_id).where(Transaction.user_id == user.id)).all()
    incomes = sum((r.amount for r in rows if r.entry_type == "income"), Decimal("0"))
    expenses = sum((r.amount for r in rows if r.entry_type != "income"), Decimal("0"))
    pending = [(r.description, r.amount) for r in rows if r.entry_type != "income" and not r.is_paid]
    pending_total = sum((amount for _, amount in pending), Decimal("0"))
    sys_prompt = "Você é um orientador financeiro familiar brasileiro. Use apenas os dados recebidos. Não declare que um valor é caro ou barato em termos absolutos. Relacione metas à renda, despesas, contas pendentes e ao prazo. Seja realista: não prometa resultado e não recomende deixar contas essenciais sem pagar."
    usr_prompt = f"Meta: {goal.title}. Valor-alvo: R$ {goal.target_amount}. Já reservado: R$ {goal.current_amount}. Prazo: {goal.target_date or 'não definido'}. Histórico total de entradas: R$ {incomes}; despesas: R$ {expenses}; contas não pagas: R$ {pending_total}. Contas pendentes: {pending[:20]}. Dê um plano curto: quanto falta, quais contas pendentes merecem atenção e uma sugestão mensal prática para avançar na meta."
    try:
        insight.content = call_ai_api(user, sys_prompt, usr_prompt)
        insight.status = "completed"
    except httpx.HTTPStatusError as error:
        logger.warning("AI provider rejected goal analysis for user %s with HTTP %s", user.id, error.response.status_code)
        insight.status = "failed"
        if error.response.status_code == 429:
            insight.content = "Limite de requisições/cota excedido no provedor de IA (HTTP 429 Rate Limit). Aguarde um momento e tente novamente."
        else:
            insight.content = f"O provedor de IA recusou a análise (HTTP {error.response.status_code})."
    except Exception:
        logger.exception("Could not generate goal analysis for user %s", user.id)
        insight.status = "failed"; insight.content = "Não foi possível concluir a análise da meta."
    db.commit(); return insight
