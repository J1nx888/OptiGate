"""Which schedules and categories reach whom (internal #256,
dashboard/services/schedule_reach.py): the category page's Schedules card
and the person, group and device pages' Categories card."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

import db
import matching
from compiled_policy import CompiledPolicy
from services.schedule_reach import NOTE_EMPTY, Target, TargetNow, blocking, ends, schedules_with_category

# A Monday, 10:00 UTC.
MONDAY_10AM = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
WEEKDAYS = "mon,tue,wed,thu,fri"
EVERY_DAY = "mon,tue,wed,thu,fri,sat,sun"


def _user(conn, name="Alex") -> int:
    return conn.execute(
        "INSERT INTO users (username, display_name, password_hash, created_at) VALUES (?, ?, 'x', ?)",
        (name.lower(), name, db.now_iso()),
    ).lastrowid


def _group(conn, name="TVs") -> int:
    return conn.execute("INSERT INTO groups (name, created_at) VALUES (?, ?)", (name, db.now_iso())).lastrowid


_next_ip = iter(range(10, 250))


def _device(conn, label, *, user_id=None, group_id=None, bound=True) -> int:
    mac = f"aa:bb:cc:dd:ee:{next(_next_ip):02x}"
    device_id = conn.execute(
        "INSERT INTO devices (mac_address, label, user_id, group_id, is_authenticated, created_at) "
        "VALUES (?, ?, ?, ?, 1, ?)",
        (mac, label, user_id, group_id, db.now_iso()),
    ).lastrowid
    if bound:
        conn.execute(
            "INSERT INTO device_bindings (device_id, mac_address, ipv4_address, first_seen_at, last_seen_at, "
            "source, active) VALUES (?, ?, ?, ?, ?, 'active_scan', 1)",
            (device_id, mac, f"192.168.1.{device_id + 100}", db.now_iso(), db.now_iso()),
        )
    return device_id


def _category(conn, name, *, is_global=False, domains=1) -> int:
    category_id = conn.execute(
        "INSERT INTO categories (name, is_global, created_at) VALUES (?, ?, ?)", (name, int(is_global), db.now_iso())
    ).lastrowid
    conn.executemany(
        "INSERT INTO category_domains (category_id, pattern, source, created_at) VALUES (?, ?, 'manual', ?)",
        [(category_id, f"{name.lower().replace(' ', '')}{n}\\.example", db.now_iso()) for n in range(domains)],
    )
    return category_id


def _schedule(conn, name, *, windows=((WEEKDAYS, "08:00", "15:00"),), is_global=False, lockout_all=False,
              is_fallback=False, users=(), groups=(), devices=(), categories=()) -> int:
    schedule_id = conn.execute(
        "INSERT INTO schedules (name, time_zone, lockout_all, is_fallback, is_global, created_at) "
        "VALUES (?, 'UTC', ?, ?, ?, ?)",
        (name, int(lockout_all), int(is_fallback), int(is_global), db.now_iso()),
    ).lastrowid
    conn.executemany("INSERT INTO schedule_windows (schedule_id, days_of_week, start_time, end_time) "
                     "VALUES (?, ?, ?, ?)", [(schedule_id, *w) for w in windows])
    for table, column, ids in (("schedule_users", "user_id", users), ("schedule_groups", "group_id", groups),
                               ("schedule_devices", "device_id", devices),
                               ("schedule_categories", "category_id", categories)):
        conn.executemany(f"INSERT INTO {table} (schedule_id, {column}) VALUES (?, ?)",
                         [(schedule_id, i) for i in ids])
    return schedule_id


def _assign(conn, category_id, *, user_id=None, group_id=None, device_id=None) -> None:
    if user_id is not None:
        conn.execute("INSERT INTO category_users (category_id, user_id) VALUES (?, ?)", (category_id, user_id))
    if group_id is not None:
        conn.execute("INSERT INTO category_groups (category_id, group_id) VALUES (?, ?)", (category_id, group_id))
    if device_id is not None:
        conn.execute("INSERT INTO category_devices (category_id, device_id) VALUES (?, ?)", (category_id, device_id))


def _override(conn, schedule_id, *, user_id=None, group_id=None, device_id=None, expires_at) -> None:
    conn.execute(
        "INSERT INTO schedule_overrides (schedule_id, user_id, group_id, device_id, expires_at, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (schedule_id, user_id, group_id, device_id, expires_at, db.now_iso()),
    )


def _rows(answer) -> list[tuple]:
    """(category name or None, schedule name or None, now) per row."""
    names = {s["id"]: s["name"] for s in answer["schedules"]}
    return [((r["category"] or {}).get("name"), names.get(r["schedule_id"]), r["now"]) for r in answer["rows"]]


def _device_row(conn, device_id):
    return conn.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()


# ---- the reasons a category reaches someone ----

def test_a_person_sees_each_category_once_per_reason_with_a_lockout_first(conn):
    alex = _user(conn)
    ipad = _device(conn, "iPad", user_id=alex)
    games = _category(conn, "Games")
    social = _category(conn, "Social", is_global=True)
    _category(conn, "Not Alex's")
    _assign(conn, games, user_id=alex)
    _schedule(conn, "School", users=[alex], categories=[games, social])
    _schedule(conn, "Bedtime", lockout_all=True, devices=[ipad], categories=[games],
              windows=((EVERY_DAY, "21:00", "06:00"),))

    answer = blocking(conn, Target.person(conn, alex), MONDAY_10AM)

    assert _rows(answer) == [
        (None, "Bedtime", False),  # a full lockout: no categories listed under it
        ("Games", None, True),
        ("Games", "School", True),
        ("Social", None, True),
        ("Social", "School", True),
    ]
    by_reason = {((r["category"] or {}).get("name"), r["schedule_id"] is not None): r for r in answer["rows"]}
    assert by_reason[("Games", False)]["via"] == [{"kind": "assigned"}]
    assert by_reason[("Social", False)]["via"] == [{"kind": "everyone"}]
    assert by_reason[(None, True)]["via"] == [{"kind": "device", "device_name": "iPad"}]


def test_a_group_is_reached_through_itself_and_its_member_devices(conn):
    tvs = _group(conn)
    lounge = _device(conn, "Lounge TV", group_id=tvs)
    games = _category(conn, "Games")
    video = _category(conn, "Video")
    _assign(conn, games, group_id=tvs)
    _assign(conn, video, device_id=lounge)
    _schedule(conn, "Evenings", groups=[tvs], categories=[video], windows=((EVERY_DAY, "18:00", "22:00"),))

    answer = blocking(conn, Target.group(conn, tvs), MONDAY_10AM)

    assert _rows(answer) == [("Games", None, True), ("Video", None, True), ("Video", "Evenings", False)]
    assert answer["rows"][1]["via"] == [{"kind": "device", "device_name": "Lounge TV"}]
    assert answer["schedules"][0]["via"] == [{"kind": "assigned"}]


def test_a_device_names_its_person_its_group_or_itself(conn):
    alex = _user(conn)
    tvs = _group(conn)
    phone = _device(conn, "Phone", user_id=alex)
    tv = _device(conn, "TV", group_id=tvs)
    games = _category(conn, "Games")
    _assign(conn, games, user_id=alex, group_id=tvs, device_id=phone)

    phone_rows = blocking(conn, Target.device(conn, _device_row(conn, phone)), MONDAY_10AM)["rows"]
    tv_rows = blocking(conn, Target.device(conn, _device_row(conn, tv)), MONDAY_10AM)["rows"]

    assert phone_rows[0]["via"] == [{"kind": "person", "person_name": "Alex"}, {"kind": "assigned"}]
    assert tv_rows[0]["via"] == [{"kind": "group", "group_name": "TVs"}]


def test_an_empty_category_is_flagged_and_a_large_one_is_claimed_for_anyone(conn, monkeypatch):
    monkeypatch.setattr(matching, "MAX_SCOPED_CATEGORY_DOMAINS", 2)
    alex = _user(conn)
    empty = _category(conn, "Empty", domains=0)
    huge = _category(conn, "Huge", domains=3)
    _assign(conn, empty, user_id=alex)
    _schedule(conn, "Mine", users=[alex], categories=[huge])
    _schedule(conn, "House", is_global=True, categories=[huge])

    rows = blocking(conn, Target.person(conn, alex), MONDAY_10AM)["rows"]

    names = {s["id"]: s["name"] for s in blocking(conn, Target.person(conn, alex), MONDAY_10AM)["schedules"]}
    assert [((r["category"] or {})["name"], names.get(r["schedule_id"]), r["note"]) for r in rows] == [
        ("Empty", None, NOTE_EMPTY),
        ("Huge", "House", None),
        ("Huge", "Mine", None),  # any size is blocked per person (16b)
    ]


# ---- active now, and until when ----

def test_a_schedule_on_now_says_when_its_window_closes(conn):
    alex = _user(conn)
    _device(conn, "iPad", user_id=alex)
    _schedule(conn, "School", users=[alex])

    school = blocking(conn, Target.person(conn, alex), MONDAY_10AM)["schedules"][0]

    assert school["on_now"] is True and school["shifted"] is False
    assert school["until"] == "2026-10-12T15:00:00Z"


def test_back_to_back_windows_run_on_to_the_last_one(conn):
    alex = _user(conn)
    _schedule(conn, "Long day", users=[alex], windows=(("mon", "08:00", "12:00"), ("mon", "12:00", "18:00")))

    assert blocking(conn, Target.person(conn, alex), MONDAY_10AM)["schedules"][0]["until"] == "2026-10-12T18:00:00Z"


def test_a_schedule_on_every_hour_has_no_end(conn):
    alex = _user(conn)
    _schedule(conn, "Always", users=[alex], windows=((EVERY_DAY, "00:00", "00:00"),))

    always = blocking(conn, Target.person(conn, alex), MONDAY_10AM)["schedules"][0]

    assert always["on_now"] is True and always["until"] is None


def test_a_shift_turns_one_schedule_on_and_the_rest_off_until_it_ends(conn):
    alex = _user(conn)
    ipad = _device(conn, "iPad", user_id=alex)
    games = _category(conn, "Games")
    school = _schedule(conn, "School", users=[alex], categories=[games])
    free = _schedule(conn, "Free time", users=[alex], windows=((WEEKDAYS, "16:00", "20:00"),))
    _override(conn, free, user_id=alex, expires_at="2026-10-12T11:30:00Z")

    answer = blocking(conn, Target.person(conn, alex), MONDAY_10AM)
    by_name = {s["name"]: s for s in answer["schedules"]}

    assert by_name["Free time"]["on_now"] is True and by_name["Free time"]["shifted"] is True
    assert by_name["Free time"]["until"] == "2026-10-12T11:30:00Z"
    assert by_name["School"]["on_now"] is False
    assert _rows(answer) == [("Games", "School", False)]
    # The device's own view agrees with the person's.
    device_view = blocking(conn, Target.device(conn, _device_row(conn, ipad)), MONDAY_10AM)
    assert [s["on_now"] for s in device_view["schedules"] if s["id"] == school] == [False]


def test_a_group_schedule_lasts_past_its_window_only_on_the_device_someone_chose_it_for(conn):
    group = _group(conn)
    bedroom = _device(conn, "Bedroom TV", group_id=group)
    _device(conn, "Living room TV", group_id=group)
    quiet = _schedule(conn, "Quiet evening", windows=((EVERY_DAY, "09:00", "12:00"),), groups=[group])
    target = Target.group(conn, group)

    def now():
        return [(row["until"], row["shifted"], row["device"] and row["device"]["name"])
                for row in TargetNow(conn, target, MONDAY_10AM).all()]

    def listed():
        [row] = blocking(conn, target, MONDAY_10AM)["schedules"]
        return row["until"], row["shifted"], row["on_devices"]

    assert now() == [("2026-10-12T12:00:00Z", False, None)]
    assert listed() == ("2026-10-12T12:00:00Z", False, [])

    # Chosen for one of its devices until later than the window.
    _override(conn, quiet, device_id=bedroom, expires_at="2026-10-12T13:00:00Z")
    assert now() == [("2026-10-12T12:00:00Z", False, None), ("2026-10-12T13:00:00Z", True, "Bedroom TV")]
    assert listed() == ("2026-10-12T12:00:00Z", False, [])


def test_a_childs_list_names_the_devices_a_schedule_is_on_for_alone(conn):
    alex = _user(conn)
    ipad = _device(conn, "iPad", user_id=alex)
    _device(conn, "Phone", user_id=alex)
    bedtime = _schedule(conn, "Bedtime", users=[alex], lockout_all=True, windows=((EVERY_DAY, "21:00", "06:00"),))

    def listed():
        [row] = blocking(conn, Target.person(conn, alex), MONDAY_10AM)["schedules"]
        return row["on_now"], row["on_devices"], row["until"]

    assert listed() == (False, [], None)

    _override(conn, bedtime, device_id=ipad, expires_at="2026-10-12T12:00:00Z")
    assert listed() == (True, ["iPad"], "2026-10-12T12:00:00Z")


def test_a_fallback_ends_when_a_regular_schedule_starts(conn):
    alex = _user(conn)
    _schedule(conn, "Lunch", users=[alex], windows=((WEEKDAYS, "12:00", "13:00"),))
    _schedule(conn, "Daytime fallback", users=[alex], is_fallback=True, windows=((WEEKDAYS, "07:00", "19:00"),))

    by_name = {s["name"]: s for s in blocking(conn, Target.person(conn, alex), MONDAY_10AM)["schedules"]}

    assert by_name["Daytime fallback"]["on_now"] is True
    assert by_name["Daytime fallback"]["until"] == "2026-10-12T12:00:00Z"


def test_the_kids_dashboard_and_the_admin_pages_give_the_same_end(conn):
    alex = _user(conn)
    ipad = _device(conn, "iPad", user_id=alex)
    school = _schedule(conn, "School", users=[alex])
    row = conn.execute("SELECT * FROM schedules WHERE id = ?", (school,)).fetchone()
    device = _device_row(conn, ipad)

    units = [{"user_id": alex, "group_id": None, "device_id": ipad}]
    assert ends(conn, row, units, MONDAY_10AM) == datetime(2026, 10, 12, 15, 0, tzinfo=timezone.utc)
    assert Target.device(conn, device).units(conn, row) == units


# ---- the category page ----

def test_the_category_page_lists_its_schedules_with_who_they_are_for(conn):
    alex = _user(conn)
    tvs = _group(conn)
    _device(conn, "iPad", user_id=alex)
    games = _category(conn, "Games")
    _schedule(conn, "School", users=[alex], groups=[tvs], categories=[games])
    _schedule(conn, "Nobody's", categories=[games])
    _schedule(conn, "House", is_global=True, categories=[games], windows=((EVERY_DAY, "21:00", "06:00"),))
    _schedule(conn, "Unrelated", is_global=True)

    rows = schedules_with_category(conn, games, MONDAY_10AM)

    assert [(s["name"], s["on_now"]) for s in rows] == [("House", False), ("Nobody's", False), ("School", True)]
    school = rows[2]
    assert school["targets"] == {"everyone": False, "users": [{"id": alex, "name": "Alex"}],
                                 "groups": [{"id": tvs, "name": "TVs"}], "devices": []}
    assert rows[0]["targets"]["everyone"] is True


def test_a_schedule_shifted_off_for_one_person_stays_on_for_the_rest(conn):
    alex, sam = _user(conn, "Alex"), _user(conn, "Sam")
    _device(conn, "Alex's iPad", user_id=alex)
    _device(conn, "Sam's iPad", user_id=sam)
    games = _category(conn, "Games")
    house = _schedule(conn, "House", is_global=True, categories=[games])
    free = _schedule(conn, "Free time", users=[alex], windows=(("sat", "10:00", "11:00"),))
    _override(conn, free, user_id=alex, expires_at="2026-10-12T12:00:00Z")

    on_now = {s["id"]: s["on_now"] for s in schedules_with_category(conn, games, MONDAY_10AM)}

    assert on_now[house] is True


# ---- agreement with enforcement ----

def _blocked_by_the_controller(conn, tmp_path, device_id, categories: dict[str, int]) -> set[str]:
    """The categories the compiled DNS policy blocks for one device: each category's one entry is a
    name no other category holds."""
    ip = conn.execute("SELECT ipv4_address FROM device_bindings WHERE device_id = ?", (device_id,)).fetchone()[0]
    policy = CompiledPolicy(conn, tmp_path, MONDAY_10AM)
    blocked = set()
    for name, category_id in categories.items():
        pattern = conn.execute("SELECT pattern FROM category_domains WHERE category_id = ?",
                               (category_id,)).fetchone()[0]
        if policy.blocks(ip, pattern.replace("\\", "")):
            blocked.add(name)
    return blocked


def _blocked_now_on_the_page(answer) -> set[str]:
    return {r["category"]["name"] for r in answer["rows"] if r["category"] and r["now"] and r["note"] is None}


@pytest.mark.parametrize("shifted", [False, True])
def test_the_device_view_lists_the_categories_the_controller_blocks(conn, tmp_path, shifted):
    alex, sam = _user(conn, "Alex"), _user(conn, "Sam")
    tvs = _group(conn)
    ipad = _device(conn, "iPad", user_id=alex)
    _device(conn, "Sam's phone", user_id=sam)
    tv = _device(conn, "TV", group_id=tvs)
    cats = {name: _category(conn, name) for name in ("Always", "Mine", "Group", "School", "Evening", "Lockout",
                                                     "Sams")}
    conn.execute("UPDATE categories SET is_global = 1 WHERE id = ?", (cats["Always"],))
    _assign(conn, cats["Mine"], device_id=ipad)
    _assign(conn, cats["Group"], group_id=tvs)
    _assign(conn, cats["Sams"], user_id=sam)
    school = _schedule(conn, "School", users=[alex], groups=[tvs], categories=[cats["School"]])
    _schedule(conn, "Evening", is_global=True, categories=[cats["Evening"]], windows=((EVERY_DAY, "18:00", "22:00"),))
    _schedule(conn, "Lockout", users=[alex], lockout_all=True, categories=[cats["Lockout"]])
    free = _schedule(conn, "Free time", users=[alex], windows=(("sat", "10:00", "11:00"),))
    if shifted:
        _override(conn, free, user_id=alex, expires_at="2026-10-12T12:00:00Z")

    for device_id in (ipad, tv):
        answer = blocking(conn, Target.device(conn, _device_row(conn, device_id)), MONDAY_10AM)
        assert _blocked_now_on_the_page(answer) == _blocked_by_the_controller(conn, tmp_path, device_id, cats), device_id
    ipad_view = blocking(conn, Target.device(conn, _device_row(conn, ipad)), MONDAY_10AM)
    assert ("School" in _blocked_now_on_the_page(ipad_view)) is not shifted
    assert school in {s["id"] for s in ipad_view["schedules"]}
