from fastapi import APIRouter, Query
from fastapi.responses import Response

from src.controllers.dependencies import Actor, Db, Writer
from src.domain.fixtures import pairing_rows
from src.domain.spec import PAIRING_COLUMNS
from src.schemas.acceptance import PairingDatasetImport, PairingDatasetInfo
from src.services import acceptance
from src.utils.csv_files import write_rows

router = APIRouter(prefix='/pairing')


@router.get('/spec')
def pairing_spec():
    from src.domain.project_info import PAIRING
    from src.domain.spec import EXAMPLE_OPTIONS, PARAMETERS
    return {**PAIRING, 'columns': PAIRING_COLUMNS, 'parameters': PARAMETERS,
            'example_options': EXAMPLE_OPTIONS}


@router.get('/demo.csv')
def demo_template(actor: Writer):
    return Response(write_rows(PAIRING_COLUMNS, pairing_rows(), protect_formulas=False),
                    media_type='text/csv',
                    headers={'Content-Disposition': 'attachment; filename="pairing-demo.csv"'})


@router.get('/datasets', response_model=list[PairingDatasetInfo])
def datasets(session: Db, actor: Actor):
    return acceptance.list_pairing_datasets(session)


@router.get('/datasets/{dataset_id}')
def dataset_detail(dataset_id: int, session: Db, actor: Writer,
                   offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
    dataset = acceptance.get_pairing_dataset(session, dataset_id)
    return {**acceptance.dataset_overview(dataset), 'rows': dataset.rows[offset:offset + limit]}


@router.post('/datasets', response_model=PairingDatasetInfo, status_code=201)
def insert_dataset(payload: PairingDatasetImport, session: Db, actor: Writer):
    return acceptance.import_pairing_dataset(session, payload.name, payload.csv, actor.id)
