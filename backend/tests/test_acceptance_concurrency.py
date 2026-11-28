"""补录与领料并发的服务层用例：按入账先后裁决。"""

import os
import tempfile
import threading
import uuid

import pytest

os.environ.setdefault('DATABASE_URL', f"sqlite:///{tempfile.mkdtemp(prefix='acc-conc-')}/{uuid.uuid4().hex}.db")
os.environ.setdefault('SEED_DEMO', 'true')

from src.config.database import Session  # noqa: E402
from migrations.bootstrap import bootstrap  # noqa: E402
from scripts.seed_demo import seed  # noqa: E402
from src.constants.workflow import Decision  # noqa: E402
from src.domain.fixtures import pairing_rows  # noqa: E402
from src.domain.spec import PAIRING_COLUMNS  # noqa: E402
from src.models.account import Account  # noqa: E402
from src.schemas.acceptance import DispenseCreate, LateRecord, LateRecords  # noqa: E402
from src.services import acceptance  # noqa: E402


def _setup(dataset_name):
    bootstrap()
    seed()
    with Session.begin() as session:
        analyst = session.query(Account).filter_by(role='analyst').first()
        rows = [r for r in pairing_rows() if r['source'] != 'late']
        dataset = acceptance.add_pairing_dataset(session, dataset_name, rows, analyst.id)
        dataset_id, analyst_id = dataset.id, analyst.id
    with Session() as session:
        analyst = session.get(Account, analyst_id)
        info = acceptance.create_run(session, type('P', (), {
            'label': dataset_name, 'dataset_id': dataset_id, 'settings': {}}), analyst)
    with Session() as session:
        admin = session.query(Account).filter_by(role='admin').first()
        acceptance.review(session, info['id'], type('R', (), {
            'decision': Decision.APPROVED, 'note': '已核对完成'}), admin)
        admin_id = admin.id
    return info['id'], analyst_id, admin_id


def test_concurrent_late_and_dispense_serialize(tmp_path):
    run_id, analyst_id, _ = _setup(f'并发裁决-{uuid.uuid4().hex[:6]}')
    barrier = threading.Barrier(2)
    results = {}

    def claim_coarse():
        with Session() as session:
            analyst = session.get(Account, analyst_id)
            barrier.wait()
            try:
                order = acceptance.dispense(session, run_id, DispenseCreate(
                    grade='coarse', idempotency_key='race-coarse', note='抢领粗档料'), analyst)
                results['dispense'] = order
            except Exception as error:  # noqa: BLE001 - 记录后断言
                results['dispense_error'] = error

    def add_late():
        with Session() as session:
            analyst = session.get(Account, analyst_id)
            barrier.wait()
            try:
                acceptance.add_late_records(session, run_id, LateRecords(records=[
                    LateRecord(reading_id='RL1', group='G1', bench='test', bag='B10', d50_um=251),
                    LateRecord(reading_id='RL2', group='G1', bench='test', bag='B12', d50_um=250),
                ]), analyst)
                results['late'] = True
            except Exception as error:  # noqa: BLE001
                results['late_error'] = error

    threads = [threading.Thread(target=claim_coarse), threading.Thread(target=add_late)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    with Session() as session:
        run, _ = acceptance.get_run(session, run_id, session.get(Account, analyst_id))
        orders = acceptance.list_dispense(session, run_id)
        # 无论先后，最终状态一致：补录使粗档停领，领料原单（若已领）保留并追检。
        assert run.result is not None
        assert run.result['acceptance']['coarse']['status'] == 'stop'
        if results.get('dispense'):
            assert orders and orders[0]['followup_required'] is True
        else:
            # 补录先入账时，随后的领料应被停领拒绝。
            assert 'dispense_error' in results
