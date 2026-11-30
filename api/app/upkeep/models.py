"""Tables for weekly upkeep: its settings (one row) and each run's results."""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class UpkeepSettings(Base):
    """When the weekly upkeep runs and what it does. There's only ever one row (id 1)."""

    __tablename__ = "upkeep_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # 0 = Monday ... 6 = Sunday, and the hour (0-23), in ``timezone``.
    weekday: Mapped[int] = mapped_column(Integer, default=0)
    hour: Mapped[int] = mapped_column(Integer, default=6)
    timezone: Mapped[str] = mapped_column(String(64), default="America/New_York")
    # Off by default: installing updates restarts containers when Docker is updated.
    install_security_updates: Mapped[bool] = mapped_column(Boolean, default=False)
    docker_cleanup: Mapped[bool] = mapped_column(Boolean, default=False)
    # Whose GitHub and Linear keys the checks use (the superuser who turned it on).
    run_as_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UpkeepRun(Base):
    __tablename__ = "upkeep_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    # "schedule", or the user who pressed Run now.
    trigger: Mapped[str] = mapped_column(String(200), default="schedule")
    status: Mapped[str] = mapped_column(String(20), default="running")
    # JSON: {"teams": [{"team_id", "team_name", "servers", "backups", "access", "errors"}]}
    summary: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
