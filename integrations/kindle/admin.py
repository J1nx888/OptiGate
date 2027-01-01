"""Integrations > Amazon Kindle (internal #612 step B4, mockup approved
2026-11-30). The service behind webapi.py; loaded by the dashboard only.

The household switch, who Amazon Kindle is on for, the approved books and
who each is approved for, and kids' requests. A book is known by its ID; its
title is the parent's or Amazon's (titles.py), and may be missing ("").
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict

import db
import integration_registry as registry
import integration_switch as switch
import system_events
from services.admin import display_name as admin_name
from services.dns_apply import apply_note
from services.person_devices import PersonDevices
from services.result import Notice, ServiceError, chain, not_found
from services.timefmt import iso_utc

from og_integrations.kindle.decision import REFUSALS, SAMPLE_NOT_APPROVED
from og_integrations.kindle.kid_books import KidBooks
from og_integrations.kindle.links import BookTitle, PastedBook
from og_integrations.kindle.paths import BookId
from og_integrations.kindle.registry import INTEGRATION
from og_integrations.kindle.titles import Titles

KEY = INTEGRATION.key


class KidAsks:
    """Kids' asks for a refused book: the Report's own request mark on the
    refusal's access_log row, so an answer here answers it there too."""

    _SELECT = (
        "SELECT l.id, l.user_id, l.series_id, l.reason, l.approval_requested_at, "
        "COALESCE(NULLIF(b.title, ''), l.series_name) AS title, "
        "COALESCE(u.display_name, d.label, d.mac_address) AS who "
        "FROM access_log l LEFT JOIN users u ON u.id = l.user_id LEFT JOIN devices d ON d.id = l.device_id "
        "LEFT JOIN kd_books b ON b.asin = l.series_id "
        "WHERE l.approval_requested_at IS NOT NULL AND l.reason IN (?, ?)"
    )

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def waiting(self) -> list[sqlite3.Row]:
        return self._conn.execute(self._SELECT + " ORDER BY l.approval_requested_at DESC", REFUSALS).fetchall()

    def get(self, log_id: int) -> sqlite3.Row | None:
        return self._conn.execute(self._SELECT + " AND l.id = ?", (*REFUSALS, log_id)).fetchone()

    def was_one(self, log_id: int) -> bool:
        return self._conn.execute("SELECT 1 FROM access_log WHERE id = ? AND reason IN (?, ?)",
                                  (log_id, *REFUSALS)).fetchone() is not None


class Bookshelf:
    """kd_books and kd_approvals. Writes belong in the caller's transaction."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def title(self, asin: str) -> str | None:
        """"" for a book without one; None for a book nobody named."""
        row = self._conn.execute("SELECT title FROM kd_books WHERE asin = ?", (asin,)).fetchone()
        return None if row is None else row["title"]

    def display_title(self, asin: str) -> str:
        return BookTitle.shown(asin, self.title(asin))

    def approved(self) -> list[dict]:
        people: dict[str, list[dict]] = defaultdict(list)
        for row in self._conn.execute(
            "SELECT a.asin, u.id, u.display_name FROM kd_approvals a JOIN users u ON u.id = a.user_id "
            "ORDER BY u.display_name COLLATE NOCASE"
        ):
            people[row["asin"]].append({"id": row["id"], "display_name": row["display_name"]})

        return [
            {"asin": row["asin"], "title": row["title"] or None, "people": people[row["asin"]]}
            for row in self._conn.execute("SELECT asin, title FROM kd_books ORDER BY title COLLATE NOCASE, asin")
            if row["asin"] in people
        ]

    def counts(self) -> dict[int, int]:
        return dict(self._conn.execute("SELECT user_id, COUNT(*) FROM kd_approvals GROUP BY user_id").fetchall())

    def put(self, asin: str, title: str, who: str) -> None:
        """Keeps a title it already has when `title` is empty."""
        self._conn.execute(
            "INSERT INTO kd_books (asin, title, added_by, added_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (asin) DO UPDATE SET title = excluded.title WHERE excluded.title != ''",
            (asin, title, who, db.now_iso()))

    def retitle(self, asin: str, title: str) -> None:
        self._conn.execute("UPDATE kd_books SET title = ? WHERE asin = ?", (title, asin))

    def approve(self, asin: str, user_ids: set[int], who: str) -> set[int]:
        """The people who did not have it before."""
        had = {row["user_id"] for row in self._conn.execute("SELECT user_id FROM kd_approvals WHERE asin = ?", (asin,))}
        self._conn.executemany(
            "INSERT OR IGNORE INTO kd_approvals (user_id, asin, approved_by, approved_at) VALUES (?, ?, ?, ?)",
            [(user_id, asin, who, db.now_iso()) for user_id in sorted(user_ids)])
        return user_ids - had

    def keep_only(self, asin: str, user_ids: set[int]) -> None:
        marks = ",".join("?" * len(user_ids))
        self._conn.execute(f"DELETE FROM kd_approvals WHERE asin = ? AND user_id NOT IN ({marks})",
                           (asin, *sorted(user_ids)))

    def remove(self, asin: str) -> None:
        """The book's title stays, for a later request."""
        self._conn.execute("DELETE FROM kd_approvals WHERE asin = ?", (asin,))


class KindleAdmin:
    """Integrations > Amazon Kindle for one database connection."""

    def __init__(self, conn: sqlite3.Connection, titles: Titles | None = None) -> None:
        self._conn = conn
        self._titles = titles or Titles(conn)
        self._books = Bookshelf(conn)
        self._asks = KidAsks(conn)
        self._kid_books = KidBooks(conn)

    # ---- the page ----

    def view(self) -> dict:
        return {
            "enabled": registry.enabled(self._conn, KEY),
            "people": self._people(),
            "books": self._books.approved(),
            "requests": [self._ask_json(ask) for ask in self._asks.waiting()],
        }

    def pending_request_count(self) -> int:
        """Requests waiting for a parent; 0 while Amazon Kindle is off."""
        return len(self._asks.waiting()) if registry.enabled(self._conn, KEY) else 0

    def _people(self) -> list[dict]:
        on = {row["id"] for row in self._conn.execute(INTEGRATION.people_sql)}
        counts, devices = self._books.counts(), PersonDevices(self._conn).by_user()
        return [
            {"id": user["id"], "display_name": user["display_name"], "enabled": user["id"] in on,
             "approved_books": counts.get(user["id"], 0), "devices": devices[user["id"]]}
            for user in self._conn.execute("SELECT id, display_name FROM users ORDER BY display_name COLLATE NOCASE")
        ]

    @staticmethod
    def _ask_json(ask: sqlite3.Row) -> dict:
        return {
            "id": ask["id"], "asin": ask["series_id"], "title": ask["title"] or None,
            "sample": ask["reason"] == SAMPLE_NOT_APPROVED, "asked_at": iso_utc(ask["approval_requested_at"]),
            "requester": {"user_id": ask["user_id"], "name": ask["who"] or "?"},
        }

    # ---- the switches ----

    def set_enabled(self, enabled: bool) -> Notice:
        """The household switch. Approvals and who is switched on are kept."""
        was = registry.enabled(self._conn, KEY)
        with db.transaction(self._conn):
            switch.set_enabled(self._conn, KEY, enabled)
            if was != enabled:
                self._log(f"{INTEGRATION.name} integration switched {'on' if enabled else 'off'} by {admin_name(self._conn)}.")

        if enabled:
            notice = Notice("kindle.enable.on",
                            "Amazon Kindle is on. Switch it on for the people whose books you approve.")
        else:
            notice = Notice("kindle.enable.off",
                            "Amazon Kindle is off. Nothing about it is changed for anyone; approvals are kept.")
        return chain(notice, [apply_note(self._conn)])

    def update_person(self, user_id: int, enabled: bool) -> Notice:
        user = self._conn.execute("SELECT id, username, display_name FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            raise self._no_person()
        if not registry.enabled(self._conn, KEY):
            raise ServiceError("kindle.disabled", "Turn on Amazon Kindle first.", status=409)

        was = registry.enabled_for_user(self._conn, KEY, user_id)
        with db.transaction(self._conn):
            switch.set_person(self._conn, KEY, user_id, enabled)
            if was != enabled:
                self._log(f"{INTEGRATION.name} integration switched {'on' if enabled else 'off'} for "
                          f"{user['username']} by {admin_name(self._conn)}.")
        return chain(Notice("kindle.person.saved", "Saved Amazon Kindle for {name}.", {"name": user["display_name"]}),
                     [apply_note(self._conn)])

    # ---- books ----

    def read_link(self, text: str) -> dict:
        """What a pasted link names, before it is added."""
        book = self._pasted(text)
        edition = self._titles.edition(book.asin)
        if not edition.opens_in_the_reader:
            raise ServiceError("kindle.book.not_kindle", "That isn't the Kindle edition ({binding}). Copy the Kindle "
                               "edition's link.", params={"binding": edition.binding}, field="link")

        return {"asin": book.asin, "title": self._books.title(book.asin) or edition.title or book.title or None}

    def add_book(self, text: str, title: str, user_ids: set[int]) -> Notice:
        book = self.read_link(text)
        return self.approve(book["asin"], user_ids, BookTitle.clean(title) or book["title"] or "")

    def approve(self, asin: str, user_ids: set[int], title: str = "") -> Notice:
        if not BookId.is_id(asin):
            raise self._no_book()
        names = self._names(user_ids)

        with db.transaction(self._conn):
            self._books.put(asin, title or self._titles.known(asin), admin_name(self._conn))
            newly = self._give(asin, user_ids)
        self._kid_books.unhide(asin, newly)
        return Notice("kindle.book.approved", "Approved {title} for {names}.",
                      {"title": self._books.display_title(asin), "names": ", ".join(names)})

    def edit_book(self, asin: str, title: str, user_ids: set[int]) -> Notice:
        """Its title, and exactly these people; none removes the approval."""
        self._require_book(asin)
        if user_ids:
            self._names(user_ids)

        with db.transaction(self._conn):
            self._books.retitle(asin, BookTitle.clean(title))
            self._books.keep_only(asin, user_ids)
            newly = self._give(asin, user_ids)
        self._kid_books.unhide(asin, newly)
        return Notice("kindle.book.saved", "Saved {title}.", {"title": self._books.display_title(asin)})

    def _give(self, asin: str, user_ids: set[int]) -> set[int]:
        """Approves a book already titled, and tells the people who newly
        have it. Runs inside the caller's write; answers with those people."""
        title = self._books.display_title(asin)
        newly = self._books.approve(asin, user_ids, admin_name(self._conn))

        self._kid_books.retitle(asin, title)
        self._kid_books.announce(asin, title, newly)
        return newly

    def remove_book(self, asin: str) -> Notice:
        self._require_book(asin)
        self._books.remove(asin)
        return Notice("kindle.book.removed",
                      "Removed the approval for {title}. Pages already loaded can still be read.",
                      {"title": self._books.display_title(asin)})

    # ---- requests ----

    def decide_request(self, log_id: int, action: str, title: str = "") -> Notice:
        """The Report's own Approve and Dismiss on the ask's row."""
        # Imported here: the Report loads report_approve.py, which loads this.
        from services import report

        ask = self._asks.get(log_id)
        if ask is None:
            if self._asks.was_one(log_id):
                raise ServiceError("kindle.request.already_decided", "That request was already answered.", status=409)
            raise not_found("kindle.request.not_found", "That request no longer exists.")

        asin = ask["series_id"]
        if action == "decline":
            report.dismiss_request(self._conn, log_id)
            return Notice("kindle.request.declined", "Declined {title}.", {"title": self._books.display_title(asin)})
        if action != "approve" or ask["user_id"] is None or not BookId.is_id(asin):
            raise ServiceError("kindle.request.bad_action", "That isn't a way to answer this request.", field="action")

        self._books.put(asin, BookTitle.clean(title), admin_name(self._conn))
        return report.approve(self._conn, log_id, "user").notice

    # ---- helpers ----

    def _log(self, text: str) -> None:
        system_events.log_event(self._conn, "integrations", "info", text)

    @staticmethod
    def _pasted(text: str) -> PastedBook:
        if PastedBook.is_short_link(text):
            raise ServiceError("kindle.book.short_link", "Short links don't hold the book's ID. Open it and copy the "
                               "long address.", field="link")

        book = PastedBook.read(text)
        if book is None:
            raise ServiceError("kindle.book.bad_link", "That isn't a link to a book on Amazon, or a book ID.",
                               field="link")
        return book

    def _names(self, user_ids: set[int]) -> list[str]:
        """Those people's names; refused when there are none, or one is gone."""
        if not user_ids:
            raise ServiceError("kindle.access.required", "Choose who this is approved for.", field="user_ids")

        found = [row["display_name"] for row in self._conn.execute(
            f"SELECT display_name FROM users WHERE id IN ({','.join('?' * len(user_ids))}) "
            "ORDER BY display_name COLLATE NOCASE", tuple(user_ids))]
        if len(found) != len(user_ids):
            raise self._no_person()
        return found

    def _require_book(self, asin: str) -> None:
        if self._books.title(asin) is None:
            raise self._no_book()

    @staticmethod
    def _no_book() -> ServiceError:
        return not_found("kindle.book.not_found", "That book no longer exists.")

    @staticmethod
    def _no_person() -> ServiceError:
        return not_found("kindle.person.not_found", "That person no longer exists.")
