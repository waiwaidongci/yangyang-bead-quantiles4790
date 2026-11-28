"""盲样配对验收与逐档领料：台账导入、补录、验收计算、复核与领料。

并发口径：补录与领料都改写同一条验收运行记录，运行表带版本号；后办者在提交时
发现版本已被先办成者改动，回滚后按先办成的状态重试。数据库层面另对运行行加写锁
串行化，保证“按入账先后裁决”。
"""

import hashlib
import json
import logging

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm.exc import StaleDataError

from src.constants.workflow import AcceptanceStatus, Decision, GradeStatus
from src.domain.pairing import analyze, parse_pairing_rows
from src.domain.spec import BLIND, LATE, PAIRING_COLUMNS, REFERENCE, TEST
from src.models.acceptance import AcceptanceReview, AcceptanceRun, DispenseOrder, PairingDataset
from src.services.audit import record, utc_stamp

MAX_RETRIES = 4


# ---------------------------------------------------------------------------
# 台账导入
# ---------------------------------------------------------------------------


def dataset_overview(dataset):
    return {'id': dataset.id, 'name': dataset.name, 'checksum': dataset.checksum,
            'count': len(dataset.rows)}


def list_pairing_datasets(session):
    statement = select(PairingDataset).order_by(PairingDataset.id.desc()).limit(100)
    return [dataset_overview(dataset) for dataset in session.scalars(statement)]


def get_pairing_dataset(session, dataset_id):
    dataset = session.get(PairingDataset, dataset_id)
    if dataset is None:
        raise LookupError('找不到盲样配对台账')
    return dataset


def add_pairing_dataset(session, name, rows, owner):
    cells = [{column: str(row[column]) if row[column] is not None else '' for column in PAIRING_COLUMNS}
             for row in rows]
    parse_pairing_rows(cells, PAIRING_COLUMNS)
    encoded = json.dumps(cells, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()
    dataset = PairingDataset(name=name, rows=cells, checksum=hashlib.sha256(encoded).hexdigest(),
                             created_by=owner)
    session.add(dataset)
    session.flush()
    return dataset


def import_pairing_dataset(session, name, csv_text, owner):
    from src.utils.csv_files import read_rows
    dataset = add_pairing_dataset(session, name, read_rows(csv_text, PAIRING_COLUMNS), owner)
    record(session, 'pairing_dataset.imported', dataset.id, owner)
    session.commit()
    return dataset_overview(dataset)


# ---------------------------------------------------------------------------
# 补录：把晚到袋标记录并入运行台账字段
# ---------------------------------------------------------------------------


def _late_cells(run) -> list[dict[str, str]]:
    return list(run.late_rows or [])


def _normalize_late_rows(incoming, existing_ids: set[str]) -> list[dict[str, str]]:
    normalized = []
    seen = set(existing_ids)
    for position, row in enumerate(incoming, start=1):
        # 晚到记录沿用盲样读数格式，stage 固定为 blind、source 固定为 late。
        cell = {column: str(row.get(column, '') or '').strip() for column in PAIRING_COLUMNS}
        cell['stage'] = BLIND
        cell['source'] = LATE
        reading_id = cell['reading_id']
        if not reading_id:
            raise ValueError(f'第 {position} 条晚到记录缺少 reading_id')
        if reading_id in seen:
            raise ValueError(f'第 {position} 条晚到记录的 reading_id 与现有记录重复：{reading_id}')
        if cell['bench'] not in (TEST, REFERENCE):
            raise ValueError(f'第 {position} 条晚到记录须为盲样读数')
        if not cell['group']:
            raise ValueError(f'第 {position} 条晚到记录须填写 group')
        if not cell['bag']:
            raise ValueError(f'第 {position} 条晚到记录须带袋标')
        if not cell['d50_um']:
            raise ValueError(f'第 {position} 条晚到记录须填写 d50_um')
        seen.add(reading_id)
        normalized.append(cell)
    return normalized


# ---------------------------------------------------------------------------
# 验收计算
# ---------------------------------------------------------------------------


def calculate_acceptance(dataset_rows, late_rows, settings):
    rows = [*dataset_rows, *late_rows]
    study = parse_pairing_rows(rows, PAIRING_COLUMNS)
    return analyze(study, settings)


def _run_info(run, review):
    result = run.result or {}
    acceptance = result.get('acceptance', {})
    return {
        'id': run.id,
        'label': run.label,
        'dataset_id': run.dataset_id,
        'created_at': run.created_at,
        'status': run.status,
        'settings': run.settings,
        'late_record_count': len(run.late_rows or []),
        'decision': review.decision if review else None,
        'acceptance': acceptance,
        'metrics': result.get('metrics') if result else None,
        'error': run.error,
    }


def _render(run, dataset_rows):
    late_rows = _late_cells(run)
    try:
        run.result = calculate_acceptance(dataset_rows, late_rows, run.settings)
        run.error = None
        run.status = AcceptanceStatus.COMPLETED
    except ValueError as error:
        run.result = None
        run.error = str(error)
        run.status = AcceptanceStatus.FAILED
    except Exception:
        logging.getLogger(__name__).exception('验收运行 %s 计算失败', run.id)
        run.result = None
        run.error = '计算遇到内部错误，请检查台账后重试。'
        run.status = AcceptanceStatus.FAILED


def _invalidate_review(session, run):
    review = session.get(AcceptanceReview, run.id)
    if review is not None:
        session.delete(review)


def _mutate(session, run_id, action):
    """补录与领料并发时按入账先后裁决。

    先对运行行执行一次 UPDATE（SQLite 借此取得写锁，PostgreSQL 则串行化该行），
    再重读运行与关联领料，确保后办者看到先办成者的提交状态；版本号冲突时回滚重试。
    """
    for _ in range(MAX_RETRIES):
        session.execute(update(AcceptanceRun).where(AcceptanceRun.id == run_id)
                        .values(version=AcceptanceRun.version + 1))
        session.expire_all()
        run = session.get(AcceptanceRun, run_id)
        if run is None:
            raise LookupError('找不到验收运行')
        try:
            action(run)
            session.commit()
            return run
        except StaleDataError:
            session.rollback()
    raise HTTPException(409, '补录与领料并发冲突，请刷新后按最新状态重试')


def create_run(session, payload, actor):
    dataset = get_pairing_dataset(session, payload.dataset_id)
    settings = dict(payload.settings or {})
    run = AcceptanceRun(
        label=payload.label, dataset_id=dataset.id, created_by=actor.id,
        created_at=utc_stamp(), status=AcceptanceStatus.PENDING, settings=settings,
        late_rows=[],
    )
    _render(run, dataset.rows)
    session.add(run)
    session.flush()
    record(session, 'acceptance.queued', run.id, actor.id)
    session.commit()
    return _run_info(run, None)


def get_run(session, run_id, actor):
    from src.constants.workflow import Role
    run = session.get(AcceptanceRun, run_id)
    review = session.get(AcceptanceReview, run.id) if run else None
    if run is None or (actor.role == Role.VIEWER and (
            review is None or review.decision != Decision.APPROVED)):
        raise LookupError('找不到可查看的验收运行')
    return run, review


def run_detail(session, run_id, actor):
    run, review = get_run(session, run_id, actor)
    return {**_run_info(run, review), 'result': run.result,
            'review': review_info(review) if review else None,
            'dispense': list_dispense(session, run_id)}


def list_runs(session, actor):
    from src.constants.workflow import Role
    statement = (select(AcceptanceRun, AcceptanceReview)
                 .outerjoin(AcceptanceReview, AcceptanceRun.id == AcceptanceReview.run_id)
                 .order_by(AcceptanceRun.id.desc()).limit(100))
    if actor.role == Role.VIEWER:
        statement = statement.where(AcceptanceReview.decision == Decision.APPROVED)
    return [_run_info(run, review) for run, review in session.execute(statement)]


def add_late_records(session, run_id, payload, actor):
    dataset = None

    def action(run):
        nonlocal dataset
        dataset = get_pairing_dataset(session, run.dataset_id)
        existing_ids = {row['reading_id'] for row in dataset.rows}
        existing_ids.update(cell['reading_id'] for cell in _late_cells(run))
        incoming = [item.model_dump() for item in payload.records]
        run.late_rows = [*_late_cells(run), *_normalize_late_rows(incoming, existing_ids)]
        # 补录改变结果，原复核结论失效，须按新清单重新复核。
        _invalidate_review(session, run)
        _render(run, dataset.rows)
        # 重算后某档转停领时，既有领料原单保留并置追检。
        _flag_followups(session, run)
        record(session, 'acceptance.late_recorded', run.id, actor.id)

    run = _mutate(session, run_id, action)
    return _run_info(run, session.get(AcceptanceReview, run.id))


def _locked_run(session, run_id):
    run = session.scalar(select(AcceptanceRun).where(AcceptanceRun.id == run_id).with_for_update())
    if run is None:
        raise LookupError('找不到验收运行')
    return run


# ---------------------------------------------------------------------------
# 复核
# ---------------------------------------------------------------------------


def review_info(review):
    return {'run_id': review.run_id, 'decision': review.decision, 'note': review.note,
            'created_at': review.created_at}


def review(session, run_id, payload, actor):
    run = _locked_run(session, run_id)
    if run.status != AcceptanceStatus.COMPLETED or run.result is None:
        raise HTTPException(409, '仅成功完成的验收运行可复核')
    if session.get(AcceptanceReview, run_id) is not None:
        raise HTTPException(409, '该运行已复核，仅可复核一次')
    item = AcceptanceReview(run_id=run_id, reviewer_id=actor.id, decision=payload.decision,
                            note=payload.note, created_at=utc_stamp())
    session.add(item)
    run.status = (AcceptanceStatus.APPROVED if payload.decision == Decision.APPROVED
                  else AcceptanceStatus.REJECTED)
    record(session, 'review.' + payload.decision, run_id, actor.id)
    session.commit()
    return review_info(item)


# ---------------------------------------------------------------------------
# 领料：按档领用通过的条目，幂等
# ---------------------------------------------------------------------------


def _grade_items(run, grade):
    if not run.result:
        return []
    return [item for item in run.result['items']
            if item['converted_grade'] == grade and item['acceptance'] == GradeStatus.PASS]


def dispense_info(order):
    return {'order_id': order.id, 'run_id': order.run_id, 'grade': order.grade,
            'idempotency_key': order.idempotency_key, 'sample_ids': order.sample_ids,
            'note': order.note, 'followup_required': order.followup_required,
            'followup_reason': order.followup_reason, 'created_at': order.created_at}


def list_dispense(session, run_id):
    orders = session.scalars(select(DispenseOrder).where(DispenseOrder.run_id == run_id)
                             .order_by(DispenseOrder.id)).all()
    return [dispense_info(order) for order in orders]


def _accepted_grade(run, grade):
    if not run.result:
        return False
    return bool(run.result['acceptance'].get(grade, {}).get('passed'))


def dispense(session, run_id, payload, actor):
    """按档领料：仅复核通过且该档验收通过时领用；幂等键重试返回原单。"""

    def action(run):
        existing = session.scalar(select(DispenseOrder).where(
            DispenseOrder.run_id == run_id,
            DispenseOrder.idempotency_key == payload.idempotency_key))
        if existing is not None:
            # 幂等重试：仍按最新验收回填追检，再返回原单。
            _flag_followups(session, run)
            return
        review = session.get(AcceptanceReview, run_id)
        if review is None or review.decision != Decision.APPROVED:
            raise HTTPException(409, '验收复核通过后才可按档领料')
        if not _accepted_grade(run, payload.grade):
            raise HTTPException(409, f'{payload.grade} 档本期停领，不能领料')
        items = _grade_items(run, payload.grade)
        order = DispenseOrder(
            run_id=run_id, grade=payload.grade, idempotency_key=payload.idempotency_key,
            sample_ids=[item['sample_id'] for item in items],
            note=payload.note, followup_required=False, followup_reason=None,
            created_by=actor.id, created_at=utc_stamp())
        session.add(order)
        session.flush()
        # 与本次领料同一事务回填追检：该档最新验收已停领的既有原单保留并追检。
        _flag_followups(session, run)
        record(session, 'dispense.' + payload.grade, run_id, actor.id)

    _mutate(session, run_id, action)
    session.expire_all()
    order = session.scalar(select(DispenseOrder).where(
        DispenseOrder.run_id == run_id, DispenseOrder.idempotency_key == payload.idempotency_key))
    return dispense_info(order)


def _flag_followups(session, run):
    """该档最新验收已不通过时，既有领料原单保留并置追检；恢复通过则撤销追检。"""
    orders = session.scalars(select(DispenseOrder).where(DispenseOrder.run_id == run.id)).all()
    for order in orders:
        if _accepted_grade(run, order.grade):
            order.followup_required = False
            order.followup_reason = None
        else:
            order.followup_required = True
            order.followup_reason = f'{order.grade} 档在最新验收中停领，原单保留并追检'
