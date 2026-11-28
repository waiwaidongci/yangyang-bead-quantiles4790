from sqlalchemy import JSON, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.config.database import Base


class PairingDataset(Base):
    """盲样配对台账：使用独立列集，与分级台账分开存放。"""

    __tablename__ = 'pairing_datasets'

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(140), unique=True)
    checksum: Mapped[str] = mapped_column(String(64))
    rows: Mapped[list] = mapped_column(JSON)
    created_by: Mapped[int] = mapped_column(ForeignKey('accounts.id'))


class AcceptanceRun(Base):
    """一次盲样配对验收：配对台账、晚到补录、最新验收结果与版本号。

    补录与领料都改写同一条运行记录，用版本号让后办者读到先办成的状态。
    """

    __tablename__ = 'acceptance_runs'

    id: Mapped[int] = mapped_column(primary_key=True)
    label: Mapped[str] = mapped_column(String(140))
    dataset_id: Mapped[int] = mapped_column(ForeignKey('pairing_datasets.id'), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    created_at: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)
    settings: Mapped[dict] = mapped_column(JSON)
    late_rows: Mapped[list] = mapped_column(JSON, default=list)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # 补录与领料并发提交时，后办者凭版本号发现状态已变，随后按先办成的状态重试。
    __mapper_args__ = {'version_id_col': version}


class AcceptanceReview(Base):
    __tablename__ = 'acceptance_reviews'

    run_id: Mapped[int] = mapped_column(ForeignKey('acceptance_runs.id'), primary_key=True)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    decision: Mapped[str] = mapped_column(String(16))
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(32))


class DispenseOrder(Base):
    """逐档领料单；按档领用通过验收的分档单条目。幂等键保证重试不重复领料。"""

    __tablename__ = 'dispense_orders'
    __table_args__ = (UniqueConstraint('run_id', 'idempotency_key', name='uq_dispense_run_key'),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('acceptance_runs.id'), index=True)
    grade: Mapped[str] = mapped_column(String(16), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    sample_ids: Mapped[list] = mapped_column(JSON)
    note: Mapped[str] = mapped_column(Text)
    # 该档后续转停领时，已领原单保留并置追检标记。
    followup_required: Mapped[bool] = mapped_column(default=False)
    followup_reason: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    created_at: Mapped[str] = mapped_column(String(32))
