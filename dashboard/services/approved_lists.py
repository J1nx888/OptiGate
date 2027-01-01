"""What is approved for a person in each integration, for the Kids
Dashboard (internal #226, the internal design notes).

One ApprovedSource per integration answers for the calling device's
person; ApprovedLists draws the sections from the service tiles, so a
section exists exactly when its tile does, and knows nothing about any
one integration. The child can take an item off their own list and put
it back: a tidy-up that changes nothing a device may reach.
"""
from __future__ import annotations

import sqlite3
from typing import ClassVar

import integration_folders
import integration_registry
from services import youtube_watch
from services.approved_source import ApprovedSource, AudienceSource
from services.kid_home import KidDevice, NowAndNext, ServiceTiles
from services.result import Notice, ServiceError
from services.users import SHOW_APPROVALS


class YouTubeSource(ApprovedSource):
    """The Watch page's own lists: the same rules and the same removals."""

    KEY = integration_registry.YOUTUBE

    def __init__(self, conn: sqlite3.Connection, device: KidDevice, client_ip: str) -> None:
        super().__init__(conn, device, client_ip)

        self._viewer = youtube_watch.resolve_viewer(conn, client_ip)

    def items(self, kind: str) -> list[dict]:
        removed = youtube_watch.removed_items(self._conn, self._viewer)

        if kind == "channel":
            kept = [self._item(kind, c["channel_id"], c["title"], thumbnail_url=c["thumbnail_url"],
                               notes=self._channel_notes(c))
                    for c in youtube_watch.kept_channels(self._conn, self._viewer)]
            hidden = [self._item(kind, c["channel_id"], c["title"], thumbnail_url=c["thumbnail_url"], hidden=True)
                      for c in removed["channels"]]
        else:
            kept = [self._item(kind, v["video_id"], v["title"], thumbnail_url=v["thumbnail_url"])
                    for v in youtube_watch.kept_videos(self._conn, self._viewer)]
            hidden = [self._item(kind, v["video_id"], v["title"], thumbnail_url=v["thumbnail_url"], hidden=True)
                      for v in removed["videos"]]

        return self._by_title(kept + hidden)

    def _channel_notes(self, channel: sqlite3.Row) -> tuple[str, ...]:
        shorts = bool(channel["include_shorts"]) and self._viewer.options.include_shorts

        return tuple(note for note, on in (("shorts", shorts), ("live", bool(channel["include_live"]))) if on)

    def remove(self, kind: str, target_id: str) -> Notice:
        return youtube_watch.remove_from_page(self._conn, self._viewer, kind, target_id)

    def put_back(self, kind: str, target_id: str) -> Notice:
        return youtube_watch.put_back(self._conn, self._viewer, kind, target_id)


class CrunchyrollSource(AudienceSource):
    """The person's approved shows (`user_shows`), the ones the proxy's
    show check allows."""

    KEY = integration_registry.CRUNCHYROLL
    APPROVALS = SHOW_APPROVALS

    def items(self, kind: str) -> list[dict]:
        hidden = self.removed_ids()
        rows = self._conn.execute(
            "SELECT series_id, series_name FROM user_shows WHERE user_id = ?", (self._device.user_id,)
        ).fetchall()

        return self._by_title([self._item(kind, r["series_id"], r["series_name"], hidden=r["series_id"] in hidden)
                               for r in rows])


class ApprovedLists:
    """The calling device's person's lists, one section per service tile
    that has a source."""

    SOURCES: ClassVar[dict[str, type[ApprovedSource]]] = {
        YouTubeSource.KEY: YouTubeSource,
        CrunchyrollSource.KEY: CrunchyrollSource,
        **{name: part.SOURCE for name, part in integration_folders.FOLDERS.modules("approved_list")},
    }

    def __init__(self, conn: sqlite3.Connection, device: KidDevice, client_ip: str,
                 sources: dict[str, type[ApprovedSource]] | None = None) -> None:
        self._conn = conn
        self._device = device
        self._client_ip = client_ip
        self._sources = sources if sources is not None else self.SOURCES

    def sections(self) -> list[dict]:
        return [self._section_json(tile) for tile in self._tiles()]

    def page(self, integration: str, kind: str, page: int) -> dict:
        return self._source(integration, kind).page(kind, page)

    def remove(self, integration: str, kind: str, target_id: str) -> Notice:
        return self._source(integration, kind).remove(kind, target_id)

    def put_back(self, integration: str, kind: str, target_id: str) -> Notice:
        return self._source(integration, kind).put_back(kind, target_id)

    def _tiles(self) -> list[dict]:
        """The person's service tiles that have a list. A device with no
        person has none."""
        if self._device.user_id is None:
            return []

        rules = NowAndNext(self._conn, self._device).now()

        return [tile for tile in ServiceTiles(self._conn, self._device, rules).to_json()
                if tile["key"] in self._sources and integration_registry.get(tile["key"]).approved_kinds]

    def _section_json(self, tile: dict) -> dict:
        source = self._sources[tile["key"]](self._conn, self._device, self._client_ip)
        kinds = integration_registry.get(tile["key"]).approved_kinds

        return {
            "integration": tile["key"],
            "service": tile["name"],
            "counts": [{"kind": kind, "count": source.count(kind)} for kind in kinds],
            "url": tile["url"],
            "external": tile["external"],
            "blocked": tile["blocked"],
        }

    def _source(self, integration: str, kind: str) -> ApprovedSource:
        """The source, when the integration is on for the person and lists
        this kind. Anything else answers as an unknown one does."""
        tile = next((tile for tile in self._tiles() if tile["key"] == integration), None)

        if tile is None or kind not in integration_registry.get(integration).approved_kinds:
            raise ServiceError("kids.approved.not_found", "There is no such list.", status=404)

        return self._sources[integration](self._conn, self._device, self._client_ip)
