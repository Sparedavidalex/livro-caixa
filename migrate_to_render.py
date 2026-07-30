"""
Script de migração de dados do Banco Local (PostgreSQL local ou SQLite) para o PostgreSQL do Render.
Uso: python migrate_to_render.py "COLE_A_EXTERNAL_DATABASE_URL_DO_RENDER_AQUI"
"""
import sys
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import Category, Goal, GoalInsight, ImportJob, Insight, Period, Section, Transaction, User


def migrate():
    if len(sys.argv) < 2:
        render_url = input("Cole a External Database URL do Render: ").strip()
    else:
        render_url = sys.argv[1].strip()

    if not render_url:
        print("Erro: Forneça a URL externa do PostgreSQL do Render.")
        return

    if render_url.startswith("postgres://"):
        render_url = render_url.replace("postgres://", "postgresql+psycopg://", 1)
    elif render_url.startswith("postgresql://") and "+psycopg" not in render_url and "+psycopg2" not in render_url:
        render_url = render_url.replace("postgresql://", "postgresql+psycopg://", 1)

    # Local Engine (tenta PostgreSQL local do docker compose em 127.0.0.1 e localhost)
    local_engine = None
    for local_url in (
        "postgresql+psycopg://ledger:ledger@127.0.0.1:5432/ledger",
        "postgresql+psycopg://ledger:ledger@localhost:5432/ledger",
        "sqlite:///./ledger.db"
    ):
        try:
            connect_args = {"connect_timeout": 3} if "sqlite" not in local_url else {}
            engine_candidate = create_engine(local_url, connect_args=connect_args)
            with engine_candidate.connect() as conn:
                # Verifica se a tabela 'users' existe
                if "sqlite" in local_url:
                    res = conn.execute(select(1).select_from(User)).first()
                else:
                    res = conn.execute(select(1).select_from(User)).first()
            local_engine = engine_candidate
            db_type = "SQLite local" if "sqlite" in local_url else "PostgreSQL local (Docker)"
            print(f"✅ Conectado com sucesso ao {db_type}!")
            break
        except Exception:
            continue

    if not local_engine:
        print("❌ Não foi possível encontrar um banco de dados local com dados.")
        print("💡 DICA: Se você usou o Docker localmente, certifique-se de que o container do banco está rodando (execute 'docker compose up db' no terminal).")
        return

    try:
        print("⏳ Conectando ao PostgreSQL do Render...")
        render_engine = create_engine(render_url, connect_args={"connect_timeout": 10})
        with render_engine.connect() as conn:
            pass
        print("✅ Conectado ao PostgreSQL do Render com sucesso!")
    except Exception as err:
        print(f"❌ Erro ao conectar no Render: {err}")
        print("💡 DICA: Verifique se você copiou o 'External Database URL' (e não o Internal).")
        return

    with Session(local_engine) as local_session, Session(render_engine) as render_session:
        # 1. Migrar Usuários
        users = local_session.scalars(select(User)).all()
        print(f"📦 Migrando {len(users)} usuários...")
        for u in users:
            existing = render_session.get(User, u.id)
            if not existing:
                render_session.add(User(
                    id=u.id, email=u.email, password_hash=u.password_hash,
                    groq_api_key_encrypted=u.groq_api_key_encrypted,
                    ai_provider=u.ai_provider, ai_model=u.ai_model,
                    created_at=u.created_at
                ))
        render_session.commit()

        # 2. Migrar Períodos
        periods = local_session.scalars(select(Period)).all()
        print(f"📦 Migrando {len(periods)} períodos...")
        for p in periods:
            existing = render_session.get(Period, p.id)
            if not existing:
                render_session.add(Period(id=p.id, user_id=p.user_id, year=p.year, month=p.month, label=p.label, created_at=p.created_at))
        render_session.commit()

        # 3. Migrar Seções
        sections = local_session.scalars(select(Section)).all()
        print(f"📦 Migrando {len(sections)} seções...")
        for s in sections:
            existing = render_session.get(Section, s.id)
            if not existing:
                render_session.add(Section(id=s.id, user_id=s.user_id, name=s.name, sort_order=s.sort_order, color=s.color))
        render_session.commit()

        # 4. Migrar Categorias
        categories = local_session.scalars(select(Category)).all()
        print(f"📦 Migrando {len(categories)} categorias...")
        for c in categories:
            existing = render_session.get(Category, c.id)
            if not existing:
                render_session.add(Category(id=c.id, user_id=c.user_id, section_id=c.section_id, name=c.name, sort_order=c.sort_order))
        render_session.commit()

        # 5. Migrar Transações
        transactions = local_session.scalars(select(Transaction)).all()
        print(f"📦 Migrando {len(transactions)} transações...")
        for t in transactions:
            existing = render_session.get(Transaction, t.id)
            if not existing:
                render_session.add(Transaction(
                    id=t.id, user_id=t.user_id, period_id=t.period_id,
                    section_id=t.section_id, category_id=t.category_id,
                    description=t.description, amount=t.amount,
                    entry_type=t.entry_type, due_date=t.due_date,
                    is_paid=t.is_paid, source_row_key=t.source_row_key,
                    created_at=t.created_at, updated_at=t.updated_at
                ))
        render_session.commit()

        # 6. Migrar Metas
        goals = local_session.scalars(select(Goal)).all()
        print(f"📦 Migrando {len(goals)} metas...")
        for g in goals:
            existing = render_session.get(Goal, g.id)
            if not existing:
                render_session.add(Goal(
                    id=g.id, user_id=g.user_id, title=g.title,
                    target_amount=g.target_amount, current_amount=g.current_amount,
                    target_date=g.target_date, status=g.status,
                    created_at=g.created_at, updated_at=g.updated_at
                ))
        render_session.commit()

        # 7. Migrar Insights
        insights = local_session.scalars(select(Insight)).all()
        print(f"📦 Migrando {len(insights)} insights...")
        for i in insights:
            existing = render_session.get(Insight, i.id)
            if not existing:
                render_session.add(Insight(
                    id=i.id, user_id=i.user_id, period_id=i.period_id,
                    content=i.content, model=i.model, status=i.status,
                    created_at=i.created_at
                ))
        render_session.commit()

    print("\n🎉 Migração concluída com sucesso! Todos os seus dados locais estão agora no Render.")


if __name__ == "__main__":
    migrate()
