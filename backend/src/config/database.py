from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .settings import DATABASE_URL


class Base(DeclarativeBase):
    pass


if DATABASE_URL.startswith('sqlite'):
    # 补录与领料可能并发写同一条运行记录；给写锁留出等待时间而不是立即报错。
    engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args={'timeout': 30})
else:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
Session = sessionmaker(bind=engine, expire_on_commit=False)


@event.listens_for(engine, 'connect')
def configure_sqlite(connection, _):
    if engine.dialect.name == 'sqlite':
        connection.execute('PRAGMA foreign_keys = ON')
        connection.execute('PRAGMA busy_timeout = 30000')


def session_scope():
    with Session() as session:
        yield session
