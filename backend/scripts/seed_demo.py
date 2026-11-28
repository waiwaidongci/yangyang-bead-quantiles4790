import json

from sqlalchemy import func, select

from migrations.bootstrap import bootstrap
from src.config.database import Session
from src.constants.workflow import Role
from src.domain.fixtures import demo_rows, pairing_rows
from src.domain.project_info import PAIRING, PROJECT
from src.models.acceptance import PairingDataset
from src.models.account import Account
from src.models.dataset import Dataset
from src.services.catalog import add_dataset
from src.services.acceptance import add_pairing_dataset
from src.utils.security import hash_password


def seed():
    with Session.begin() as session:
        owner = None
        for role in Role:
            email = f'{role.value}@demo.local'
            account = session.scalar(select(Account).where(Account.email == email))
            if account is None:
                account = Account(email=email, role=role, password_hash=hash_password('Demo-2611!'))
                session.add(account)
                session.flush()
            if role == Role.ADMIN:
                owner = account.id
        name = PROJECT['dataset_name']
        dataset = session.scalar(select(Dataset).where(Dataset.name == name))
        if not dataset:
            dataset = add_dataset(session, name, demo_rows(), owner)
        pairing_name = PAIRING['dataset_name']
        pairing = session.scalar(select(PairingDataset).where(PairingDataset.name == pairing_name))
        if not pairing:
            pairing = add_pairing_dataset(session, pairing_name, pairing_rows(), owner)
        return {'accounts': session.scalar(select(func.count()).select_from(Account)),
                'datasets': session.scalar(select(func.count()).select_from(Dataset)),
                'pairing_datasets': session.scalar(select(func.count()).select_from(PairingDataset)),
                'demo_rows': len(dataset.rows),
                'pairing_rows': len(pairing.rows),
                'checksum': dataset.checksum, 'pairing_checksum': pairing.checksum}


if __name__ == '__main__':
    bootstrap()
    print(json.dumps(seed(), ensure_ascii=False))
