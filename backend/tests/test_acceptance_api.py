"""盲样配对验收接口用例：导入、复核、按档领料、幂等与补录失效复核。"""

import os
import tempfile
import uuid

import pytest

_TMP = tempfile.mkdtemp(prefix='acceptance-')
os.environ['DATABASE_URL'] = f'sqlite:///{_TMP}/{uuid.uuid4().hex}.db'
os.environ['SEED_DEMO'] = 'true'

from fastapi.testclient import TestClient  # noqa: E402

from src.main import app  # noqa: E402


@pytest.fixture(scope='module')
def client():
    with TestClient(app) as test_client:
        yield test_client


def _token(client, email):
    response = client.post('/api/auth/login', json={'email': email, 'password': 'Demo-2611!'})
    assert response.status_code == 200
    return {'Authorization': f'Bearer {response.json()["access_token"]}'}


@pytest.fixture(scope='module')
def analyst(client):
    return _token(client, 'analyst@demo.local')


@pytest.fixture(scope='module')
def admin(client):
    return _token(client, 'admin@demo.local')


@pytest.fixture(scope='module')
def viewer(client):
    return _token(client, 'viewer@demo.local')


def _dataset_id(client, analyst):
    return client.get('/api/pairing/datasets', headers=analyst).json()[0]['id']


def _new_run(client, analyst, label):
    response = client.post('/api/acceptance', headers=analyst,
                           json={'label': label, 'dataset_id': _dataset_id(client, analyst), 'settings': {}})
    assert response.status_code == 201, response.text
    return response.json()['id']


def _import_without_late(client, analyst, name):
    """导入剔除晚到记录后的配对台账，建立粗档原登记通过的运行。"""
    from src.domain.fixtures import pairing_rows
    from src.domain.spec import PAIRING_COLUMNS
    from src.utils.csv_files import write_rows

    rows = [row for row in pairing_rows() if row['source'] != 'late']
    csv_text = write_rows(PAIRING_COLUMNS, rows, protect_formulas=False)
    dataset = client.post('/api/pairing/datasets', headers=analyst,
                          json={'name': name, 'csv': csv_text})
    assert dataset.status_code == 201, dataset.text
    response = client.post('/api/acceptance', headers=analyst,
                           json={'label': name, 'dataset_id': dataset.json()['id'], 'settings': {}})
    assert response.status_code == 201, response.text
    return response.json()['id']


def test_demo_acceptance_two_sets(client, analyst):
    run_id = _new_run(client, analyst, '交班验收')
    body = client.get(f'/api/acceptance/{run_id}', headers=analyst).json()
    acceptance = body['result']['acceptance']
    assert acceptance['medium']['status'] == 'pass'
    assert acceptance['fine']['status'] == 'stop'
    # 粗档原登记通过、晚到覆盖后停领。
    assert acceptance['coarse'] == {'passed': False, 'status': 'stop',
                                    'sets': {'original': True, 'late': False}}


def test_dispense_requires_review_and_passes_grade(client, analyst, admin):
    run_id = _new_run(client, analyst, '领料前复核')
    # 未复核不可领料。
    blocked = client.post(f'/api/acceptance/{run_id}/dispense', headers=analyst,
                         json={'grade': 'medium', 'idempotency_key': 'k1', 'note': '领用中档料'})
    assert blocked.status_code == 409
    assert client.post(f'/api/acceptance/{run_id}/review', headers=admin,
                       json={'decision': 'approved', 'note': '已核对完成'}).status_code == 201
    # 中档通过，可领；粗档停领，不可领。
    ok = client.post(f'/api/acceptance/{run_id}/dispense', headers=analyst,
                     json={'grade': 'medium', 'idempotency_key': 'k2', 'note': '领用中档料'})
    assert ok.status_code == 201, ok.text
    assert ok.json()['sample_ids']  # medium 档有两个可领条目
    stop = client.post(f'/api/acceptance/{run_id}/dispense', headers=analyst,
                      json={'grade': 'coarse', 'idempotency_key': 'k3', 'note': '领用粗档料'})
    assert stop.status_code == 409


def test_dispense_idempotent(client, analyst, admin):
    run_id = _new_run(client, analyst, '幂等领料')
    client.post(f'/api/acceptance/{run_id}/review', headers=admin,
                json={'decision': 'approved', 'note': '已核对完成'})
    first = client.post(f'/api/acceptance/{run_id}/dispense', headers=analyst,
                        json={'grade': 'medium', 'idempotency_key': 'same', 'note': '领用中档料'})
    second = client.post(f'/api/acceptance/{run_id}/dispense', headers=analyst,
                         json={'grade': 'medium', 'idempotency_key': 'same', 'note': '领用中档料'})
    assert first.status_code == second.status_code == 201
    assert first.json()['order_id'] == second.json()['order_id']
    orders = client.get(f'/api/acceptance/{run_id}/dispense', headers=analyst).json()
    assert len(orders) == 1


def test_late_record_invalidates_review_and_flags_followup(client, analyst, admin):
    run_id = _import_without_late(client, analyst, '补录失效复核台账')
    client.post(f'/api/acceptance/{run_id}/review', headers=admin,
                json={'decision': 'approved', 'note': '已核对完成'})
    # 无晚到记录时粗档原登记即通过，可先领。
    order = client.post(f'/api/acceptance/{run_id}/dispense', headers=analyst,
                        json={'grade': 'coarse', 'idempotency_key': 'coarse-1', 'note': '领用粗档料'})
    assert order.status_code == 201, order.text
    # 补录两条晚到袋标使粗档停领，复核失效。
    late = client.post(f'/api/acceptance/{run_id}/late-records', headers=analyst,
                      json={'records': [
                          {'reading_id': 'LATE-1', 'group': 'G1', 'bench': 'test', 'bag': 'B10', 'd50_um': 251},
                          {'reading_id': 'LATE-2', 'group': 'G1', 'bench': 'test', 'bag': 'B12', 'd50_um': 250},
                      ]})
    assert late.status_code == 200, late.text
    detail = client.get(f'/api/acceptance/{run_id}', headers=analyst).json()
    assert detail['decision'] is None  # 补录令原复核失效
    # 已领原单保留并置追检。
    orders = client.get(f'/api/acceptance/{run_id}/dispense', headers=analyst).json()
    assert orders[0]['followup_required'] is True


def test_viewer_only_sees_approved(client, analyst, admin, viewer):
    run_id = _new_run(client, analyst, '查阅限制')
    assert client.get(f'/api/acceptance/{run_id}', headers=viewer).status_code == 404
    client.post(f'/api/acceptance/{run_id}/review', headers=admin,
                json={'decision': 'approved', 'note': '已核对完成'})
    assert client.get(f'/api/acceptance/{run_id}', headers=viewer).status_code == 200


def test_export_requires_approval_and_carries_acceptance(client, analyst, admin, viewer):
    run_id = _new_run(client, analyst, '分档单下载')
    assert client.get(f'/api/acceptance/{run_id}/export/items', headers=admin).status_code == 409
    client.post(f'/api/acceptance/{run_id}/review', headers=admin,
                json={'decision': 'approved', 'note': '已核对完成'})
    items = client.get(f'/api/acceptance/{run_id}/export/items', headers=viewer)
    assert items.status_code == 200
    header = items.text.lstrip('﻿').splitlines()[0]
    assert 'acceptance' in header  # 分档单带上验收结果
    grades = client.get(f'/api/acceptance/{run_id}/export/grades', headers=viewer)
    assert grades.status_code == 200
