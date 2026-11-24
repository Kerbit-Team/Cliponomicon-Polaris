from dataclasses import dataclass

from app.modules.steam.domain.ports import SteamGameRepository
from app.modules.steam.domain.steam_game import SteamGame
from app.shared.domain.unit_of_work import UnitOfWork


class InvalidSteamGameError(Exception):
    pass


@dataclass(frozen=True)
class StoreSteamGameCommand:
    appid: int
    name: str


class StoreSteamGame:
    def __init__(
        self,
        steam_game_repository: SteamGameRepository,
        unit_of_work: UnitOfWork,
    ) -> None:
        self.steam_game_repository = steam_game_repository
        self.unit_of_work = unit_of_work

    def execute(self, command: StoreSteamGameCommand) -> SteamGame:
        try:
            appid = int(command.appid)
        except (TypeError, ValueError):
            raise InvalidSteamGameError

        name = command.name.strip()

        if appid <= 0 or not name:
            raise InvalidSteamGameError

        steam_game = self.steam_game_repository.upsert_by_appid(appid, name)
        self.unit_of_work.commit()
        return steam_game
