"""SQLAlchemy engines and sessions.

Two databases (D1, D9): the public catalogue (rebuildable, can be deleted at any time) and the
private app DB (vault, cases, audit). Keeping them apart means the catalogue can be shared or
rebuilt without touching personal data.
"""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class CatalogueBase(DeclarativeBase):
    pass


class AppBase(DeclarativeBase):
    pass


_settings = get_settings()
catalogue_engine = create_engine(_settings.catalogue_db_url, connect_args={"check_same_thread": False})
app_engine = create_engine(_settings.app_db_url, connect_args={"check_same_thread": False})
CatalogueSession = sessionmaker(catalogue_engine, expire_on_commit=False)
AppSession = sessionmaker(app_engine, expire_on_commit=False)


def init_db() -> None:
    # Import models so they register on the metadata before create_all.
    from app.cases import models as _cases  # noqa: F401
    from app.catalogue import models as _catalogue  # noqa: F401
    from app.vault import models as _vault  # noqa: F401

    CatalogueBase.metadata.create_all(catalogue_engine)
    from app.catalogue.ingest import ensure_current

    ensure_current()  # reload a catalogue that predates the current columns
    AppBase.metadata.create_all(app_engine)
    from app.vault.migrate import migrate

    migrate(app_engine)  # columns added to existing tables since they were created
    from app.vault.catalog import seed

    seed()  # seed vault key definitions (#84); idempotent


def catalogue_session() -> Iterator[Session]:
    with CatalogueSession() as session:
        yield session


def app_session() -> Iterator[Session]:
    with AppSession() as session:
        yield session
