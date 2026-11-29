from app import audit, db, health
from app.services import save_setting


def test_cards_report_what_is_missing(app):
    with app.app_context():
        snap = health.snapshot()
        keys = [card['key'] for card in snap['cards']]
        assert keys[0] == 'worker', 'a dead worker is the worst thing on a fresh install'
        worker = next(c for c in snap['cards'] if c['key'] == 'worker')
        assert worker['state'] == 'bad'
        agents = next(c for c in snap['cards'] if c['key'] == 'agents')
        assert agents['state'] == 'warn' and 'none enrolled' in agents['value']
        assert snap['state'] == 'bad'


def test_a_live_worker_and_reporting_agent_clear_the_cards(app):
    with app.app_context():
        save_setting('_worker_heartbeat', audit.now())
        db.q("INSERT INTO devices (hostname, ring, api_key_hash, last_seen, created_at) VALUES (?,?,?,?,?)",
             ('HOSP-FILESRV01', 'pilot', 'x', audit.now(), audit.now()))
        snap = health.snapshot()
        states = {card['key']: card['state'] for card in snap['cards']}
        assert states['worker'] == 'ok'
        assert states['agents'] == 'ok'
        assert states['commands'] == 'ok'
        assert states['database'] == 'ok'
        assert snap['state'] == 'ok'
