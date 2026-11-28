from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, constr

from src.constants.workflow import AcceptanceStatus, Decision
from src.domain.spec import COARSE, FINE, MEDIUM

Grade = Annotated[str, Field(pattern=f'^({FINE}|{MEDIUM}|{COARSE})$')]


class PairingDatasetImport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Annotated[str, constr(strip_whitespace=True, min_length=2, max_length=140)]
    csv: str = Field(min_length=5, max_length=600_000)


class PairingDatasetInfo(BaseModel):
    id: int
    name: str
    checksum: str
    count: int


class RunCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    label: str = Field(min_length=2, max_length=140)
    dataset_id: int = Field(gt=0)
    settings: dict[str, Any] = Field(default_factory=dict, max_length=20)


class LateRecord(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    reading_id: str = Field(min_length=1, max_length=80)
    group: str = Field(min_length=1, max_length=80)
    bench: str = Field(min_length=1, max_length=16)
    bag: str = Field(min_length=1, max_length=80)
    d50_um: float | int | str


class LateRecords(BaseModel):
    model_config = ConfigDict(extra='forbid')
    records: list[LateRecord] = Field(min_length=1, max_length=400)


class RunInfo(BaseModel):
    id: int
    label: str
    dataset_id: int
    created_at: str
    status: AcceptanceStatus
    settings: dict
    late_record_count: int
    decision: str | None
    acceptance: dict
    metrics: dict | None
    error: str | None


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    decision: Decision
    note: str = Field(min_length=4, max_length=1000)


class ReviewInfo(ReviewCreate):
    run_id: int
    created_at: str


class DispenseCreate(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    grade: Grade
    idempotency_key: str = Field(min_length=1, max_length=128)
    note: str = Field(min_length=4, max_length=1000)


class DispenseInfo(BaseModel):
    order_id: int
    run_id: int
    grade: str
    idempotency_key: str
    sample_ids: list[str]
    note: str
    followup_required: bool
    followup_reason: str | None
    created_at: str
