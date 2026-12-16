"""Async persistence (SQLAlchemy 2.0 + aiosqlite; swap driver for Postgres)."""
from __future__ import annotations
import uuid
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import String, DateTime, func, select
from app.schemas import DesignRecord, DesignStatus
from app.config import get_settings


class Base(DeclarativeBase):
    pass


class DesignRow(Base):
    __tablename__ = "designs"
    design_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")
    report_json: Mapped[str | None] = mapped_column(String, nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    signature: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True),
                                                 server_default=func.now())


def _resolve_url() -> str:
    url = get_settings().db_url
    if url.startswith("postgresql+asyncpg"):
        return url.replace("postgresql+asyncpg", "sqlite+aiosqlite")
    if url == "postgresql+asyncpg://bim:bim@localhost:5432/bim":
        return "sqlite+aiosqlite:///./bim.db"
    return url


_engine = create_async_engine(_resolve_url(), echo=False)
Session = async_sessionmaker(_engine, class_=AsyncSession, expire_on_commit=False)


async def init_db() -> None:
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def save_record(rec: DesignRecord, report_json: str) -> None:
    async with Session() as s:
        s.add(DesignRow(design_id=str(rec.design_id), project_id=str(rec.project_id),
                        status=rec.status.value, report_json=report_json))
        await s.commit()


async def get_record(design_id: uuid.UUID) -> DesignRow | None:
    async with Session() as s:
        return (await s.execute(select(DesignRow).where(
            DesignRow.design_id == str(design_id)))).scalar_one_or_none()
