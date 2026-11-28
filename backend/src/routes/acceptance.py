from fastapi import APIRouter
from fastapi.responses import Response

from src.controllers.dependencies import Actor, Admin, Db, Writer
from src.schemas.acceptance import (
    DispenseCreate,
    DispenseInfo,
    LateRecords,
    ReviewCreate,
    ReviewInfo,
    RunCreate,
    RunInfo,
)
from src.services import acceptance
from src.services.export import acceptance_csv
from src.utils.csv_files import write_rows

router = APIRouter(prefix='/acceptance')


@router.get('', response_model=list[RunInfo])
def list_all(session: Db, actor: Actor):
    return acceptance.list_runs(session, actor)


@router.post('', response_model=RunInfo, status_code=201)
def create(payload: RunCreate, session: Db, actor: Writer):
    return acceptance.create_run(session, payload, actor)


@router.get('/{run_id}')
def detail(run_id: int, session: Db, actor: Actor):
    return acceptance.run_detail(session, run_id, actor)


@router.post('/{run_id}/late-records', response_model=RunInfo)
def late_records(run_id: int, payload: LateRecords, session: Db, actor: Writer):
    return acceptance.add_late_records(session, run_id, payload, actor)


@router.post('/{run_id}/review', response_model=ReviewInfo, status_code=201)
def review(run_id: int, payload: ReviewCreate, session: Db, actor: Admin):
    return acceptance.review(session, run_id, payload, actor)


@router.get('/{run_id}/dispense')
def dispense_orders(run_id: int, session: Db, actor: Actor):
    acceptance.get_run(session, run_id, actor)
    return acceptance.list_dispense(session, run_id)


@router.post('/{run_id}/dispense', response_model=DispenseInfo, status_code=201)
def dispense(run_id: int, payload: DispenseCreate, session: Db, actor: Writer):
    return acceptance.dispense(session, run_id, payload, actor)


@router.get('/{run_id}/export/{key}')
def export(run_id: int, key: str, session: Db, actor: Actor):
    table = acceptance_csv(session, run_id, key, actor)
    return Response(write_rows(table['columns'], table['rows']), media_type='text/csv',
                    headers={'Content-Disposition': f'attachment; filename="acceptance-{run_id}-{key}.csv"'})
