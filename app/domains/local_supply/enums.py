from enum import IntEnum, StrEnum


class WarzoneFaction(IntEnum):
    CALDARI = 500001
    GALLENTE = 500004
    MINMATAR = 500002
    AMARR = 500003


class SmallShipGroup(IntEnum):
    FRIGATE = 25
    DESTROYER = 420
    ASSAULT_FRIGATE = 324
    COVERT_OPS = 830
    INTERCEPTOR = 831
    STEALTH_BOMBER = 834
    ELECTRONIC_ATTACK_FRIGATE = 893
    TACTICAL_DESTROYER = 1305
    COMMAND_DESTROYER = 1534
    LOGISTICS_FRIGATE = 1527


class SupplyPriceBasis(StrEnum):
    LOCAL_LISTING = "local_listing"
    SCENARIO = "scenario"


class FWFaction(StrEnum):
    AMARR = "amarr"
    CALDARI = "caldari"
    MINMATAR = "minmatar"
    GALLENTE = "gallente"

    @property
    def faction_id(self) -> int:
        return int(WarzoneFaction[self.name])
