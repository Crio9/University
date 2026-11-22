"""Sources enabled for the student opportunities catalog."""
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class CatalogSource:
    id: str
    platform: str
    state: Literal["active", "manual", "pending_access"]
    url: str
    hosts: tuple[str, ...] = ()


SOURCES = {
    source.id: source for source in (
        CatalogSource("dstu_live", "telegram", "active", "https://t.me/dstu_live"),
        CatalogSource("rndtechevents", "telegram", "active", "https://t.me/rndtechevents"),
        CatalogSource("timepad", "timepad", "active", "https://api.timepad.ru/v1/events"),
        CatalogSource("hack_rnd", "website", "manual", "https://www.hack-rnd.ru/",
                      ("hack-rnd.ru", "www.hack-rnd.ru")),
        CatalogSource("centrinvest", "website", "manual", "https://www.centrinvest.ru/social-projects/career",
                      ("centrinvest.ru", "www.centrinvest.ru")),
        CatalogSource("dstu_leader_id", "website", "manual", "https://leader-id.ru/places/1027",
                      ("leader-id.ru", "www.leader-id.ru")),
        CatalogSource("dstu_vk", "vk", "pending_access", "https://vk.com/donstu"),
        CatalogSource("rndtech_vk", "vk", "pending_access", "https://vk.com/rndtech"),
    )
}
