"""SQLAlchemy ORM models for WebScrapePro."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    """Return a naive UTC timestamp for consistent SQLite DateTime comparisons."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    """Declarative base class for all WebScrapePro ORM models."""


class Site(Base):
    """Configured e-commerce site schema and scrape schedule."""

    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    adapter_name: Mapped[str] = mapped_column(String(100), nullable=False)
    scrape_interval_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    min_delay_seconds: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_scraped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    products: Mapped[list[Product]] = relationship(
        back_populates="site",
        cascade="all, delete-orphan",
    )
    job_logs: Mapped[list[ScrapeJobLog]] = relationship(
        back_populates="site",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Site(id={self.id}, name={self.name!r}, adapter={self.adapter_name!r})>"


class Product(Base):
    """Tracked e-commerce product."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    site_id: Mapped[int] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    sku: Mapped[str | None] = mapped_column(String(100), nullable=True)
    category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    url: Mapped[str] = mapped_column(String(1000), unique=True, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )

    site: Mapped[Site] = relationship(back_populates="products")
    price_history: Mapped[list[PriceHistory]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="PriceHistory.scraped_at.asc()",
    )
    alerts: Mapped[list[AlertConfig]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<Product(id={self.id}, name={self.name!r}, sku={self.sku!r})>"


class PriceHistory(Base):
    """Time-series price observation for a tracked product."""

    __tablename__ = "price_history"
    __table_args__ = (
        UniqueConstraint("product_id", "scraped_at", name="uq_price_product_scraped_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    price: Mapped[float] = mapped_column(Float, nullable=False)
    original_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="USD", nullable=False)
    in_stock: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    scraped_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False, index=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    record_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    product: Mapped[Product] = relationship(back_populates="price_history")

    def __repr__(self) -> str:
        return (
            f"<PriceHistory(id={self.id}, product_id={self.product_id}, "
            f"price={self.price}, scraped_at={self.scraped_at})>"
        )


class AlertConfig(Base):
    """User-configurable price threshold alert for a product."""

    __tablename__ = "alert_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_price: Mapped[float] = mapped_column(Float, nullable=False)
    min_drop_percent: Mapped[float | None] = mapped_column(Float, nullable=True)
    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False)
    notify_on_all_time_low: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    cooldown_hours: Mapped[int] = mapped_column(Integer, default=24, nullable=False)
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    product: Mapped[Product] = relationship(back_populates="alerts")
    notifications: Mapped[list[AlertNotificationLog]] = relationship(
        back_populates="alert_config",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return (
            f"<AlertConfig(id={self.id}, product_id={self.product_id}, "
            f"target_price={self.target_price}, active={self.is_active})>"
        )


class AlertNotificationLog(Base):
    """Audit log of price drop alert and digest emails."""

    __tablename__ = "alert_notification_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alert_config_id: Mapped[int | None] = mapped_column(
        ForeignKey("alert_configs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    triggered_price: Mapped[float] = mapped_column(Float, nullable=False)
    threshold_price: Mapped[float] = mapped_column(Float, nullable=False)
    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), default="instant", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="sent", nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    alert_config: Mapped[AlertConfig | None] = relationship(back_populates="notifications")


class ScrapeJobLog(Base):
    """Execution history for scheduled and manual scrape jobs."""

    __tablename__ = "scrape_job_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    job_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    products_attempted: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    products_succeeded: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    products_failed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    site: Mapped[Site | None] = relationship(back_populates="job_logs")
