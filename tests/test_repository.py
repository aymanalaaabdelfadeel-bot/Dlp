"""The repository path is typed by a person, so it is tested before it is saved."""

import os

import pytest
from app import db, repository


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def test_the_path_must_be_absolute_and_outside_protected_data(app, monkeypatch):
    monkeypatch.setenv('HOSPITAL_SHARE_PATH', r'\\HOSP-FILESRV01\Records')
    monkeypatch.setenv('FILEGUARD_STATE_ROOT', r'D:\FileGuard\state')
    for bad in (r'relative\path', r'\\HOSP-FILESRV01\Records\repo', r'D:\FileGuard\state\repo'):
        with pytest.raises(ValueError):
            repository.validate_path(bad)
    assert repository.validate_path(r'D:\FileGuard\repository') == r'D:\FileGuard\repository'


def test_nothing_is_saved_before_a_test_has_run(app, tmp_path):
    target = str(tmp_path / 'repository')
    with pytest.raises(ValueError, match='Test the destination first'):
        repository.save({'repository_root': target}, 'admin')
    assert repository.current()['repository_root'] == ''


def test_a_local_path_is_resolved_and_written_then_saved(app, tmp_path):
    target = str(tmp_path / 'repository')
    result = repository.run_test(target, 'admin')
    checks = {row['check_name']: row for row in result['tests']}
    assert checks['resolve']['status'] == 'ok' and checks['write']['status'] == 'ok'
    assert checks['resolve']['ran_from'] and checks['write']['ran_from']
    # A local path has no host, so ping and traceroute say so rather than pretending to pass.
    assert checks['ping']['status'] == 'skipped'
    saved = repository.save({'repository_root': target}, 'admin')
    assert saved['repository_root'] == target and saved['verified_at']


def test_a_share_is_not_claimed_as_resolved_from_the_console(app):
    result = repository.run_test(r'\\nas01\fileguard', 'admin')
    checks = {row['check_name']: row for row in result['tests']}
    assert checks['resolve']['status'] == 'skipped'
    assert 'worker' in checks['resolve']['detail']
    # The ping did run here, and it records the host it ran from.
    assert checks['ping']['ran_from']


def test_a_share_named_by_an_ip_is_accepted_and_probed_by_that_address(app, monkeypatch):
    calls = []
    monkeypatch.setattr(repository, "_run", lambda command, timeout=20: (calls.append(command), ("ok", "1 packets", __import__("time").monotonic()))[1])
    result = repository.run_test(r"\\192.168.1.10\share", "admin")
    checks = {row["check_name"]: row for row in result["tests"]}
    assert checks["ping"]["status"] == "ok"
    assert calls and calls[0][-1] == "192.168.1.10"
    assert calls[1][-1] == "192.168.1.10"


def test_renaming_the_label_does_not_re_run_the_test(app, tmp_path):
    target = str(tmp_path / "repository")
    repository.run_test(target, "admin")
    first = repository.save({"repository_root": target, "repository_name": "Main repository"}, "admin")
    assert first["repository_name"] == "Main repository" and first["verified_at"]
    renamed = repository.save({"repository_root": target, "repository_name": "Old site archive"}, "admin")
    assert renamed["repository_name"] == "Old site archive"
    assert renamed["verified_at"] == first["verified_at"]
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='repository.rename'", one=True)["c"] == 1


def test_a_failed_test_blocks_the_save_unless_an_operator_overrides_it(app, tmp_path, monkeypatch):
    target = str(tmp_path / 'repository')
    repository.run_test(target, 'admin')
    # Make the write check fail for the same path: a file where the folder should be.
    for name in os.listdir(target):
        os.remove(os.path.join(target, name))
    os.rmdir(target)
    with open(target, 'w', encoding='utf-8') as handle:
        handle.write('not a folder')
    repository.run_test(target, 'admin')
    with pytest.raises(ValueError, match='failed for'):
        repository.save({'repository_root': target}, 'admin')
    saved = repository.save({'repository_root': target, 'override_reason': 'NAS is being moved tonight'},
                            'admin')
    assert saved['repository_root'] == target
    assert db.q("SELECT COUNT(*) AS c FROM audit WHERE action='repository.override'", one=True)['c'] == 1
