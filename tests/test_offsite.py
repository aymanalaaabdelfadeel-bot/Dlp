"""The off-site copy's destination, set from the console and handed to the worker on its heartbeat."""

import pytest
from app import db, offsite


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def test_the_copy_is_off_until_someone_turns_it_on(app):
    settings = offsite.current()
    assert settings["enabled"] is False
    assert offsite.for_agent() is None


def test_saving_a_destination_hands_it_to_the_worker(app):
    saved = offsite.save({
        "enabled": True,
        "destination_root": "E:\\FileGuardOffsite",
        "key_file": "C:\\ProgramData\\NileHopeFileGuard\\offsite.key",
        "interval_minutes": 30,
        "max_files_per_run": 500,
        "verify_everything": True,
    }, "admin")
    assert saved["enabled"] is True and saved["interval_minutes"] == 30
    payload = offsite.for_agent()
    assert payload == {
        "enabled": True,
        "destinationRoot": "E:\\FileGuardOffsite",
        "keyFile": "C:\\ProgramData\\NileHopeFileGuard\\offsite.key",
        "intervalMinutes": 30,
        "maxFilesPerRun": 500,
        "verifyEverything": True,
    }
    entry = db.q("SELECT * FROM audit WHERE action='offsite.settings'", one=True)
    assert entry and "enabled=True" in entry["outcome"]


def test_a_unc_share_is_accepted(app):
    saved = offsite.save({"enabled": True, "destination_root": "\\\\nas01\\fileguard-offsite",
                          "key_file": "C:\\keys\\offsite.key"}, "admin")
    assert saved["destination_root"] == "\\\\nas01\\fileguard-offsite"


def test_turning_it_on_without_a_destination_or_key_is_refused(app):
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "", "key_file": "C:\\keys\\k"}, "admin")
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": ""}, "admin")
    assert offsite.current()["enabled"] is False


def test_a_relative_destination_is_refused(app):
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "offsite", "key_file": "C:\\keys\\k"}, "admin")


def test_the_interval_and_the_run_ceiling_are_bounded(app):
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": "C:\\k",
                      "interval_minutes": 0}, "admin")
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": "C:\\k",
                      "interval_minutes": 5000}, "admin")
    with pytest.raises(ValueError):
        offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": "C:\\k",
                      "max_files_per_run": 0}, "admin")


def test_switching_it_off_stops_the_worker_copy_without_losing_the_settings(app):
    offsite.save({"enabled": True, "destination_root": "E:\\Off", "key_file": "C:\\k"}, "admin")
    offsite.save({"enabled": False, "destination_root": "E:\\Off", "key_file": "C:\\k"}, "admin")
    assert offsite.for_agent() is None
    assert offsite.current()["destination_root"] == "E:\\Off"
