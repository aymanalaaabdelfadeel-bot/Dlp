"""The attendance feed: the fingerprint export, read, deduplicated, and turned into a day's window."""

import pytest
from app import attendance, db


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        for table in ("attendance_settings", "attendance_files", "attendance_punches", "attendance_map"):
            db.q(f"DELETE FROM {table}")
        yield


CSV_EXPORT = """User ID,Name,Date,Time,In/Out,Device
1001,NILEHOPE ahmed,2026-11-30,07:58:12,In,ENTRANCE-1
1001,NILEHOPE ahmed,2026-11-30,15:04:40,Out,ENTRANCE-1
1002,mona,30/11/2026,19:02:00,In,ENTRANCE-2
"""

TERMINAL_DUMP = """1001\t2026-11-30 07:58:12\t0\t1
1001\t2026-11-30 15:04:40\t1\t1
"""


def test_a_named_header_export_is_read(app):
    punches = attendance.parse(CSV_EXPORT)
    assert len(punches) == 3
    assert punches[0] == {"clock_id": "1001", "punched_at": "2026-11-30T07:58:12Z", "direction": "in"}
    assert punches[1]["direction"] == "out"
    assert punches[2]["punched_at"] == "2026-11-30T19:02:00Z"


def test_the_terminal_dump_is_read_too(app):
    punches = attendance.parse(TERMINAL_DUMP)
    assert [punch["clock_id"] for punch in punches] == ["1001", "1001"]
    assert punches[0]["punched_at"] == "2026-11-30T07:58:12Z"


def test_an_unreadable_line_is_skipped_not_guessed(app):
    punches = attendance.parse("garbage line\n1001,not a date\n")
    assert punches == []


def test_a_folder_is_imported_once_and_only_once(app, tmp_path):
    (tmp_path / "attendance-2026-11-30.csv").write_text(CSV_EXPORT, encoding="utf-8")
    first = attendance.import_folder(str(tmp_path))
    assert first["files"] == 1 and first["punches"] == 3
    second = attendance.import_folder(str(tmp_path))
    assert second["files"] == 0 and second["punches"] == 0
    assert db.q("SELECT COUNT(*) AS c FROM attendance_punches", one=True)["c"] == 3


def test_a_changed_file_is_read_again_without_duplicating_punches(app, tmp_path):
    path = tmp_path / "attendance.csv"
    path.write_text(CSV_EXPORT, encoding="utf-8")
    attendance.import_folder(str(tmp_path))
    path.write_text(CSV_EXPORT + "1003,sara,2026-11-30,08:10:00,In,ENTRANCE-1\n", encoding="utf-8")
    second = attendance.import_folder(str(tmp_path))
    assert second["punches"] == 1
    assert db.q("SELECT COUNT(*) AS c FROM attendance_punches", one=True)["c"] == 4


def test_a_missing_folder_is_a_clear_error(app):
    with pytest.raises(ValueError) as error:
        attendance.import_folder("/nope/not/here")
    assert "not reachable" in str(error.value)


def test_an_unmapped_clocking_id_waits_instead_of_being_guessed(app, tmp_path):
    (tmp_path / "a.csv").write_text(CSV_EXPORT, encoding="utf-8")
    attendance.import_folder(str(tmp_path))
    waiting = attendance.unmapped()
    assert {row["clock_id"] for row in waiting} == {"1001", "1002"}
    assert db.q("SELECT COUNT(*) AS c FROM attendance_punches WHERE account<>''", one=True)["c"] == 0

    attendance.map_clock("1001", "NILEHOPE\\ahmed", "admin")
    assert db.q(
        "SELECT COUNT(*) AS c FROM attendance_punches WHERE account=?", ("NILEHOPE\\ahmed",), one=True
    )["c"] == 2
    assert {row["clock_id"] for row in attendance.unmapped()} == {"1002"}


def test_a_day_window_is_first_in_to_last_out(app, tmp_path):
    (tmp_path / "a.csv").write_text(CSV_EXPORT, encoding="utf-8")
    attendance.import_folder(str(tmp_path))
    attendance.map_clock("1001", "NILEHOPE\\ahmed", "admin")
    window = attendance.windows("NILEHOPE\\ahmed", "2026-11-30")
    assert window["in"] == "2026-11-30T07:58:12Z"
    assert window["out"] == "2026-11-30T15:04:40Z"
    assert window["punches"] == 2

    padded = attendance.windows("NILEHOPE\\ahmed", "2026-11-30", grace_minutes=15)
    assert padded["in"] == "2026-11-30T07:43:12Z"
    assert padded["out"] == "2026-11-30T15:19:40Z"


def test_a_day_with_no_punches_is_empty_not_zero(app):
    window = attendance.windows("NILEHOPE\\ahmed", "2026-12-01")
    assert window == {"account": "NILEHOPE\\ahmed", "day": "2026-12-01", "in": "", "out": "", "punches": 0}


def test_switching_the_feed_on_needs_a_folder(app):
    with pytest.raises(ValueError):
        attendance.save({"enabled": True, "folder": ""}, "admin")
    with pytest.raises(ValueError):
        attendance.save({"enabled": True, "folder": "attendance"}, "admin")
    saved = attendance.save({"enabled": True, "folder": "\\\\SRV01\\Attendance"}, "admin")
    assert saved["enabled"] is True and saved["folder"] == "\\\\SRV01\\Attendance"
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='attendance.settings.save'", one=True)["c"] == 1


def test_the_worker_pass_skips_when_the_feed_is_off(app):
    assert attendance.import_once() == {"skipped": "the attendance feed is off"}


def test_the_clocked_window_decides_instead_of_the_shift_table(app):
    from app import afterhours

    settings = afterhours.current()
    # A night nurse: the hospital says 08:00-19:00, her own punches say 19:02-07:04.
    assert afterhours.outside_working_hours(settings, "2026-11-30T22:00:00Z", "NILEHOPE\\mona")[0] is True

    db.q("DELETE FROM attendance_punches")
    db.q("DELETE FROM attendance_settings")
    db.q("DELETE FROM attendance_map")
    from app import attendance

    attendance.save({"enabled": True, "folder": "\\\\SRV01\\Attendance"}, "admin")
    for punch, direction in (("2026-11-30T17:02:00Z", "in"), ("2026-12-01T05:04:00Z", "out")):
        db.q(
            "INSERT INTO attendance_punches (event_key,clock_id,account,punched_at,direction,source_file,"
            "imported_at) VALUES (?,?,?,?,?,?,?)",
            (punch + direction, "9" + direction, "NILEHOPE\\mona", punch, direction, "a.csv", punch),
        )
    # 22:00 UTC is 00:00 in Cairo, inside her clocked window, so it is no longer outside hours.
    assert afterhours.outside_working_hours(settings, "2026-11-30T22:00:00Z", "NILEHOPE\\mona") == (False, "")
    # 09:00 UTC is 11:00 in Cairo, after she clocked out.
    outside, why = afterhours.outside_working_hours(settings, "2026-12-01T09:00:00Z", "NILEHOPE\\mona")
    assert outside is True and why == "outside their clocked hours"


def test_an_account_with_no_punches_falls_back_to_the_shift_table(app):
    from app import afterhours

    settings = afterhours.current()
    assert afterhours.outside_working_hours(settings, "2026-11-30T02:00:00Z", "NILEHOPE\\nobody")[0] is True


def _night_punches():
    from app import attendance

    attendance.save({"enabled": True, "folder": "\\\\SRV01\\Attendance"}, "admin")
    for punch, direction in (("2026-11-30T17:02:00Z", "in"), ("2026-12-01T05:04:00Z", "out")):
        db.q(
            "INSERT INTO attendance_punches (event_key,clock_id,account,punched_at,direction,source_file,"
            "imported_at) VALUES (?,?,?,?,?,?,?)",
            (punch + direction, "9" + direction, "NILEHOPE\\mona", punch, direction, "a.csv", punch),
        )


def test_the_grace_period_absorbs_a_few_minutes_around_the_clocked_window(app):
    from app import afterhours

    _night_punches()
    # 05:10 UTC is 07:10 in Cairo, six minutes after she clocked out at 07:04.
    settings = afterhours.save({**afterhours.current(), "attendance_grace_minutes": 15}, "admin")
    assert afterhours.outside_working_hours(
        settings, "2026-12-01T05:10:00Z", "NILEHOPE\\mona"
    ) == (False, "")

    # With no grace, the clock-out is the end of the window and that same minute is outside.
    settings = afterhours.save({**afterhours.current(), "attendance_grace_minutes": 0}, "admin")
    outside, why = afterhours.outside_working_hours(
        settings, "2026-12-01T05:10:00Z", "NILEHOPE\\mona"
    )
    assert outside is True and why == "outside their clocked hours"


def test_the_grace_period_defaults_to_fifteen_minutes_and_is_bounded(app):
    from app import afterhours

    assert afterhours.current()["attendance_grace_minutes"] == 15
    with pytest.raises(ValueError):
        afterhours.save({**afterhours.current(), "attendance_grace_minutes": 181}, "admin")
    with pytest.raises(ValueError):
        afterhours.save({**afterhours.current(), "attendance_grace_minutes": -1}, "admin")
    saved = afterhours.save({**afterhours.current(), "attendance_grace_minutes": 30}, "admin")
    assert saved["attendance_grace_minutes"] == 30
