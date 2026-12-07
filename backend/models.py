"""SQLAlchemy ORM models for TransAI (CMF Filings + Portfolio + Calendar + Rules + Broker Receipts)."""

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from backend.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Company(Base):
    __tablename__ = "companies"

    ticker = Column(String(24), primary_key=True, index=True)
    name = Column(String(160), nullable=False)
    rut = Column(String(20), nullable=False, index=True)
    rut_dv = Column(String(2), nullable=False, default="")
    cmf_entity_code = Column(String(32), nullable=True)
    cmf_market = Column(String(4), nullable=False, default="V")
    cmf_entity_type = Column(String(16), nullable=False, default="RVEMI")
    index_group = Column(String(16), nullable=False, default="IGPA")
    sector = Column(String(80), nullable=False, default="General")
    currency = Column(String(10), nullable=False, default="CLP")
    is_watchlist = Column(Boolean, nullable=False, default=False)

    last_price = Column(Float, nullable=True)
    market_cap = Column(Float, nullable=True)
    price_change_1d_pct = Column(Float, nullable=True)
    price_updated_at = Column(DateTime(timezone=True), nullable=True)

    documents = relationship("Document", back_populates="company", cascade="all, delete-orphan")
    analyses = relationship("AnalysisReport", back_populates="company", cascade="all, delete-orphan")
    events = relationship("MaterialEvent", back_populates="company", cascade="all, delete-orphan")
    position = relationship("PortfolioPosition", back_populates="company", uselist=False, cascade="all, delete-orphan")
    earnings_events = relationship("EarningsEvent", back_populates="company", cascade="all, delete-orphan")


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_ticker = Column(String(24), ForeignKey("companies.ticker"), nullable=False, index=True)
    period = Column(String(16), nullable=False, index=True)
    doc_type = Column(String(32), nullable=False)  # EEFF | ANALISIS_RAZONADO | HECHO_ESENCIAL
    title = Column(String(255), nullable=False)
    published_at = Column(String(32), nullable=True)
    source_url = Column(Text, nullable=True)
    local_path = Column(Text, nullable=False)
    file_hash = Column(String(64), nullable=False, unique=True, index=True)
    page_count = Column(Integer, nullable=True)
    is_reviewed = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    company = relationship("Company", back_populates="documents")


class AnalysisReport(Base):
    __tablename__ = "analysis_reports"
    __table_args__ = (UniqueConstraint("company_ticker", "period", name="uq_analysis_company_period"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_ticker = Column(String(24), ForeignKey("companies.ticker"), nullable=False, index=True)
    period = Column(String(16), nullable=False, index=True)
    verdict = Column(String(20), nullable=False, default="NEUTRO")
    report_json = Column(Text, nullable=False)
    model_used = Column(String(64), nullable=False, default="gemini-3.5-flash-lite")
    promises_summary = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    company = relationship("Company", back_populates="analyses")


class MaterialEvent(Base):
    __tablename__ = "material_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_ticker = Column(String(24), ForeignKey("companies.ticker"), nullable=False, index=True)
    event_date = Column(String(32), nullable=False, index=True)
    title = Column(String(255), nullable=False)
    summary = Column(Text, nullable=False)
    potential_price_impact = Column(Text, nullable=False)
    sentiment = Column(String(20), nullable=False, default="NEUTRO")
    doc_id = Column(Integer, ForeignKey("documents.id"), nullable=True)
    page_number = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    company = relationship("Company", back_populates="events")


# ==========================================
# PORTFOLIO, CALENDAR, RULES & RECEIPTS
# ==========================================
class PortfolioPosition(Base):
    """User's stock classification: TENGO | QUIERO_COMPRAR | QUIERO_VENDER | OBSERVANDO."""

    __tablename__ = "portfolio_positions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_ticker = Column(String(24), ForeignKey("companies.ticker"), nullable=False, unique=True, index=True)
    status = Column(String(24), nullable=False, default="OBSERVANDO")  # TENGO | QUIERO_COMPRAR | QUIERO_VENDER | OBSERVANDO
    shares = Column(Float, nullable=True)
    avg_buy_price = Column(Float, nullable=True)
    target_buy_price = Column(Float, nullable=True)
    limit_buy_price = Column(Float, nullable=True)   # Sumum / Ganga compra (aún más bajo)
    target_sell_price = Column(Float, nullable=True)
    limit_sell_price = Column(Float, nullable=True)  # Sumum / Techo venta (si todo sale perfecto)
    notes = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    company = relationship("Company", back_populates="position")


class PortfolioTransaction(Base):
    """Buy/Sell/Dividend transaction log (manual or safely parsed from broker receipt)."""

    __tablename__ = "portfolio_transactions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_ticker = Column(String(24), ForeignKey("companies.ticker"), nullable=True, index=True)
    raw_symbol = Column(String(64), nullable=True)
    tx_type = Column(String(20), nullable=False)  # COMPRA | VENTA | DIVIDENDO
    tx_date = Column(String(32), nullable=False, index=True)  # YYYY-MM-DD
    shares = Column(Float, nullable=True)
    price_per_share = Column(Float, nullable=True)
    total_amount = Column(Float, nullable=True)
    currency = Column(String(10), nullable=False, default="CLP")
    broker_name = Column(String(80), nullable=True)
    source = Column(String(32), nullable=False, default="MANUAL")  # MANUAL | CORREO_RECIBO | COMPROBANTE_TEXTO
    source_ref = Column(String(255), nullable=True, unique=True)  # Message-ID or SHA hash for dedup
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class EarningsEvent(Base):
    """Calendar of upcoming/past quarterly result delivery dates & ex-dividend dates."""

    __tablename__ = "earnings_events"
    __table_args__ = (UniqueConstraint("company_ticker", "event_type", "event_date", name="uq_earnings_event"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_ticker = Column(String(24), ForeignKey("companies.ticker"), nullable=False, index=True)
    event_type = Column(String(24), nullable=False, default="RESULTADOS")  # RESULTADOS | DIVIDENDO | JUNTA
    event_date = Column(String(32), nullable=False, index=True)  # YYYY-MM-DD
    period = Column(String(24), nullable=True)  # e.g. 2026-Q4
    status = Column(String(24), nullable=False, default="ESTIMADA")  # ESTIMADA | CONFIRMADA | PUBLICADO
    source = Column(String(32), nullable=False, default="YFINANCE")  # YFINANCE | CMF | MANUAL
    notes = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    company = relationship("Company", back_populates="earnings_events")


class TradingRule(Base):
    """User's personal investment rules (quantitative thresholds OR natural-language checklist evaluated by AI)."""

    __tablename__ = "trading_rules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(160), nullable=False)
    action_type = Column(String(20), nullable=False, default="COMPRA")  # COMPRA | VENTA | ALERTA
    rule_mode = Column(String(20), nullable=False, default="CUANTITATIVA")  # CUANTITATIVA | TEXTO_IA
    company_ticker = Column(String(24), ForeignKey("companies.ticker"), nullable=True)  # NULL = all followed stocks
    metric_key = Column(String(40), nullable=True)  # pe_ltm | ev_ebitda_ltm | fcf_yield_ltm_pct | last_price | verdict | target_buy | target_sell | red_flags_alta
    operator = Column(String(12), nullable=True)  # < | <= | > | >= | ==
    threshold_value = Column(String(64), nullable=True)
    rule_text = Column(Text, nullable=True)  # Free-text rule or uploaded rulebook excerpt
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class RuleAlert(Base):
    """Alert generated when a company satisfies an active TradingRule."""

    __tablename__ = "rule_alerts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    rule_id = Column(Integer, ForeignKey("trading_rules.id"), nullable=True)
    company_ticker = Column(String(24), ForeignKey("companies.ticker"), nullable=False, index=True)
    action_type = Column(String(20), nullable=False)  # COMPRA | VENTA | ALERTA
    title = Column(String(200), nullable=False)
    reason = Column(Text, nullable=False)
    is_dismissed = Column(Boolean, nullable=False, default=False)
    triggered_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class QuarterNote(Base):
    """Investor's personal reading notes per company & quarter: what management showed vs. hid."""

    __tablename__ = "quarter_notes"
    __table_args__ = (UniqueConstraint("company_ticker", "period", name="uq_quarter_note"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    company_ticker = Column(String(24), ForeignKey("companies.ticker"), nullable=False, index=True)
    period = Column(String(16), nullable=False, index=True)
    what_they_showed = Column(Text, nullable=True)
    what_they_hid = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)
