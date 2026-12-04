"""Person A's tables (ingested data + ingest log). Cases/audit live in app/cases (Person B)."""
from __future__ import annotations

from sqlalchemy import Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Dma(Base):
    __tablename__ = "dma"
    dma_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    zone_code: Mapped[str] = mapped_column(String(8))
    centroid_lat: Mapped[float] = mapped_column(Float)
    centroid_lon: Mapped[float] = mapped_column(Float)
    population_est: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pipe_km_est: Mapped[float | None] = mapped_column(Float, nullable=True)
    parent_dma_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    boundary_geojson: Mapped[str | None] = mapped_column(Text, nullable=True)


class Metric(Base):
    __tablename__ = "dma_metric"
    __table_args__ = (UniqueConstraint("dma_id", "ts", "source", name="uq_metric"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dma_id: Mapped[str] = mapped_column(String(16), index=True)
    ts: Mapped[str] = mapped_column(String(20), index=True)
    metered_consumption_kl: Mapped[float] = mapped_column(Float)
    night_flow_kl_h: Mapped[float] = mapped_column(Float)
    inflow_kl: Mapped[float | None] = mapped_column(Float, nullable=True)
    flags: Mapped[str] = mapped_column(String(64), default="ok")      # pipe-separated
    ground_truth_tag: Mapped[str | None] = mapped_column(String(64), nullable=True)  # OFFLINE EVAL ONLY
    source: Mapped[str] = mapped_column(String(24), default="sample")  # sample|generated|scenario_X|holdout
    ingested_at: Mapped[str] = mapped_column(String(20))


class FlagOverlay(Base):
    """Scenario C style overlays: flags applied to a DMA's last known readings from `applies_at`."""
    __tablename__ = "metric_flag_overlay"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    dma_id: Mapped[str] = mapped_column(String(16), index=True)
    applies_at: Mapped[str] = mapped_column(String(20))
    flags: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(24))


class Report(Base):
    __tablename__ = "citizen_report"
    report_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    ts: Mapped[str] = mapped_column(String(20), index=True)
    channel: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(8))
    landmark: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dma_id_hint: Mapped[str | None] = mapped_column(String(16), nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    duplicate_of: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source: Mapped[str] = mapped_column(String(24), default="sample")


class WorkOrder(Base):
    __tablename__ = "work_order"
    wo_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dma_id: Mapped[str] = mapped_column(String(16), index=True)
    opened_at: Mapped[str] = mapped_column(String(20))
    type: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    priority_hint: Mapped[str | None] = mapped_column(String(8), nullable=True)
    sla_hours_remaining: Mapped[float | None] = mapped_column(Float, nullable=True)
    assignee_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    closed_at: Mapped[str | None] = mapped_column(String(20), nullable=True)
    resolution_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class PressureEvent(Base):
    __tablename__ = "pressure_event"
    event_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dma_id: Mapped[str] = mapped_column(String(16), index=True)
    ts_start: Mapped[str] = mapped_column(String(20))
    ts_end: Mapped[str | None] = mapped_column(String(20), nullable=True)
    severity: Mapped[str] = mapped_column(String(8))
    pressure_kpa: Mapped[float] = mapped_column(Float)
    sensor_id: Mapped[str | None] = mapped_column(String(16), nullable=True)
    feed_status: Mapped[str | None] = mapped_column(String(8), nullable=True)


class FeedStatus(Base):
    __tablename__ = "pressure_feed_status"
    sensor_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    dma_id: Mapped[str] = mapped_column(String(16), index=True)
    feed_status: Mapped[str] = mapped_column(String(8))
    last_live_at: Mapped[str] = mapped_column(String(20))
    source: Mapped[str] = mapped_column(String(24))


class CriticalSite(Base):
    __tablename__ = "critical_site"
    site_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    site_type: Mapped[str] = mapped_column(String(16))
    dma_id: Mapped[str] = mapped_column(String(16), index=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)


class Crew(Base):
    __tablename__ = "crew"
    crew_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    crew_name: Mapped[str] = mapped_column(String(64))
    crew_type: Mapped[str] = mapped_column(String(24))
    assignee_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    shift: Mapped[str] = mapped_column(String(8))
    shift_start: Mapped[str] = mapped_column(String(20))
    shift_end: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(12))
    base_zone_code: Mapped[str | None] = mapped_column(String(8), nullable=True)
    max_jobs_per_shift: Mapped[int] = mapped_column(Integer, default=1)


class Landmark(Base):
    __tablename__ = "landmark"
    landmark_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    landmark: Mapped[str] = mapped_column(String(64))
    aliases: Mapped[str] = mapped_column(Text)
    dma_id: Mapped[str] = mapped_column(String(16))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)


class RejectedRow(Base):
    __tablename__ = "ingest_rejection"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_file: Mapped[str] = mapped_column(String(128))
    entity: Mapped[str] = mapped_column(String(32))
    row_number: Mapped[int] = mapped_column(Integer)
    reasons: Mapped[str] = mapped_column(Text)      # JSON list
    raw: Mapped[str] = mapped_column(Text)          # JSON object, PII-redacted
    rejected_at: Mapped[str] = mapped_column(String(20))


class ScenarioRun(Base):
    __tablename__ = "scenario_run"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scenario: Mapped[str] = mapped_column(String(2))
    applied_at: Mapped[str] = mapped_column(String(20))
    summary: Mapped[str] = mapped_column(Text)      # JSON


class AppState(Base):
    __tablename__ = "app_state"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
