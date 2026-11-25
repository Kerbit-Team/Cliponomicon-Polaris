from fastapi import Depends
from sqlalchemy.orm import Session

from app.modules.steam.application.store_steam_game import StoreSteamGame
from app.modules.steam.domain.ports import SteamGameRepository
from app.modules.steam.infrastructure.repository import SqlAlchemySteamGameRepository
from app.shared.infrastructure.db.session import get_db
from app.shared.infrastructure.providers.steam.steam_client import SteamClient
from app.shared.infrastructure.providers.steam.steamgriddb_client import SteamGridDbClient
from app.shared.domain.unit_of_work import UnitOfWork
from app.shared.wiring import get_unit_of_work
from app.modules.settings.public import read_settings
from app.modules.steam.public import SteamSettings


def _secret(value) -> str | None:
    return value.get_secret_value() if value is not None else None


def get_steam_client() -> SteamClient:
    config = read_settings(SteamSettings)
    return SteamClient(api_key=_secret(config.steam_web_api_key), base_url=config.steam_web_api_base_url)


def get_steamgriddb_client() -> SteamGridDbClient:
    config = read_settings(SteamSettings)
    return SteamGridDbClient(api_key=_secret(config.steamgriddb_api_key), base_url=config.steamgriddb_api_base_url)


def get_steam_game_repository(
    db: Session = Depends(get_db),
) -> SteamGameRepository:
    return SqlAlchemySteamGameRepository(db)


def get_store_steam_game(
    steam_game_repository: SteamGameRepository = Depends(get_steam_game_repository),
    unit_of_work: UnitOfWork = Depends(get_unit_of_work),
) -> StoreSteamGame:
    return StoreSteamGame(steam_game_repository, unit_of_work)
