from datetime import datetime, timedelta, timezone
from functools import lru_cache

import jwt
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from passlib.context import CryptContext
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    database_url: str = "sqlite:///./ledger.db"
    encryption_key: str = "VlY4S1p3UXlNSEF5TUNFMTVNVUV5TVVFMU1VRTFNVUU="
    jwt_secret: str = "jwt_secret_livro_caixa_default_key_2026_super_secret"
    jwt_expire_minutes: int = 10080
    groq_model: str = "llama-3.1-8b-instant"
    app_base_url: str = "http://localhost:8000"
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None


@lru_cache
def settings() -> Settings:
    s = Settings()
    if s.database_url:
        if s.database_url.startswith("postgres://"):
            s.database_url = s.database_url.replace("postgres://", "postgresql+psycopg://", 1)
        elif s.database_url.startswith("postgresql://") and "+psycopg" not in s.database_url and "+psycopg2" not in s.database_url:
            s.database_url = s.database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    return s


engine = create_engine(settings().database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer = HTTPBearer()


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    return pwd_context.verify(password, password_hash)


def create_token(user_id: int) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings().jwt_expire_minutes)
    return jwt.encode({"sub": str(user_id), "exp": expires}, settings().jwt_secret, algorithm="HS256")


def encrypt(value: str) -> str:
    return Fernet(settings().encryption_key.encode()).encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    return Fernet(settings().encryption_key.encode()).decrypt(value.encode()).decode()


def current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer), db: Session = Depends(get_db)):
    from app.models import User
    try:
        payload = jwt.decode(credentials.credentials, settings().jwt_secret, algorithms=["HS256"])
        user = db.get(User, int(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError):
        user = None
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Sessão inválida.")
    return user
