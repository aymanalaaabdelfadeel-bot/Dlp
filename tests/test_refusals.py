"""The refusals that carry a value, and the Arabic the console writes from their code.

A refusal built from a value cannot be translated from a dictionary keyed on the English sentence, so
the API answers with the sentence it has always sent plus a stable code and the values that filled it,
and the console builds the Arabic from that code (`apps/console/src/refusals.json`). These tests hold
the two ends together: each case drives the real code, checks the code and values that reached the
answer, and checks that the Arabic template for that code renders the sentence a person should read.

`iso` and `render` mirror `isolate` and `refusalMessage` in `apps/console/src/refusals.ts`. The
console has no test runner of its own, so the mirror is the only place the rendering rule is proven;
a change on either side belongs in the same commit as the matching change here.
"""

import json
import pathlib
import re

import pytest
from app import alerts, digest, management, refusals, report, whatsapp

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATES = json.loads(
    (ROOT / "apps" / "console" / "src" / "refusals.json").read_text(encoding="utf-8")
)
SOURCES = ROOT / "services"


def iso(value):
    """A value as the console renders it: Arabic digits for a number, isolated for anything else."""
    if isinstance(value, int) and not isinstance(value, bool):
        return "".join(chr(0x0660 + int(digit)) for digit in str(value))
    text = str(value)
    if re.search(r"[\u0600-\u06FF]", text):
        return text
    return f"\u2068{text}\u2069"


def render(code, values):
    """Mirrors refusalMessage() in apps/console/src/refusals.ts."""
    template = TEMPLATES[code]

    def substitute(match):
        name = match.group(1)
        assert name in values, f"{code} asks for {name}, the refusal carries {sorted(values)}"
        return iso(values[name])

    return re.sub(r"\{([a-z_]+)\}", substitute, template)


def raises(call):
    with pytest.raises(refusals.Refusal) as raised:
        call()
    return raised.value


def refused(exc, *, english, code, values, arabic):
    """One converted refusal: the English it still sends, its code, its values, and its Arabic."""
    assert isinstance(exc, refusals.Refusal)
    assert str(exc) == english
    assert exc.code == code
    assert exc.values == values
    assert render(code, values) == arabic


def failing(message):
    def send(*_args, **_kwargs):
        raise RuntimeError(message)

    return send


def authenticated(client):
    session = client.get('/api/console/session').json
    result = client.post(
        '/api/console/login',
        json={'username': 'admin', 'password': 'TestPassword123!'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert result.status_code == 200
    return {'X-CSRF-Token': result.json['csrf']}


# ---------- the mechanism ----------


def test_every_code_the_api_can_send_has_arabic():
    """A code with no Arabic would fall back to English on a screen that is otherwise Arabic."""
    pattern = re.compile(r'refusals\.(?:Refusal|refused)\(\s*"([a-z0-9_.]+)"')
    sent = set()
    for path in SOURCES.rglob("*.py"):
        sent.update(pattern.findall(path.read_text(encoding="utf-8")))
    assert sent, "no refusal codes found: the pattern or the conversion is wrong"
    assert sorted(sent - set(TEMPLATES)) == []
    assert sorted(set(TEMPLATES) - sent) == [], "Arabic for a code nothing sends"


def test_templates_are_arabic_and_hold_no_english_sentence():
    for code, template in TEMPLATES.items():
        assert re.search(r"[\u0600-\u06FF]", template), code
        text = re.sub(r"\{[a-z_]+\}", "", template)
        runs = re.findall(r"[A-Za-z]+(?:[ -][A-Za-z]+)*", text)
        assert all(len(run.split()) == 1 for run in runs), (code, runs)


def test_a_value_error_without_a_code_answers_as_it_always_did(client):
    """The fixed sentences keep the answer they had: one English sentence, no code, no values."""
    session = client.get('/api/console/session').json
    response = client.post(
        '/api/console/login',
        json={'username': 'admin', 'password': 'wrong'},
        headers={'X-CSRF-Token': session['csrf']},
    )
    assert response.status_code == 401
    assert response.json == {'error': 'The username or password is incorrect.'}


def test_the_console_answer_carries_the_code_and_the_values(client):
    headers = authenticated(client)
    response = client.post(
        '/api/console/whatsapp', json={'recipients': '12345'}, headers=headers
    )
    assert response.status_code == 400
    body = response.json
    assert body['error'] == (
        "'12345' is not a phone number. Include the country code, for example 201234567890."
    )
    assert body['error_code'] == 'whatsapp.number_invalid'
    assert body['error_values'] == {'number': '12345'}
    assert render(body['error_code'], body['error_values']) == (
        f"«{iso('12345')}» ليس رقم هاتف. اكتب كود الدولة، مثال 201234567890."
    )


# ---------- the notifications area ----------


def _mail_ready():
    """Alerts on, so the send paths reach the sender instead of refusing for being unconfigured."""
    alerts.save(
        {
            'enabled': True,
            'smtp_host': 'mail.hospital.local',
            'mail_from': 'fileguard@hospital.local',
            'recipients': 'it@hospital.local',
        },
        'admin',
    )


def test_notification_settings_refusals(app):
    with app.app_context():
        refused(
            raises(lambda: alerts.normalize({'recipients': 'it@hospital.local, nurse@'})),
            english="'nurse@' is not an email address.",
            code='alerts.address_invalid',
            values={'address': 'nurse@'},
            arabic=f"«{iso('nurse@')}» ليس عنوان بريد إلكتروني.",
        )
        refused(
            raises(lambda: alerts.normalize({'cooldown_minutes': 99999})),
            english=f'Repeat at most every {alerts.MIN_COOLDOWN_MINUTES}-{alerts.MAX_COOLDOWN_MINUTES} minutes.',
            code='alerts.cooldown_out_of_range',
            values={'low': alerts.MIN_COOLDOWN_MINUTES, 'high': alerts.MAX_COOLDOWN_MINUTES},
            arabic=(
                f"كرّر التنبيه كل مدة بين {iso(alerts.MIN_COOLDOWN_MINUTES)}"
                f" و{iso(alerts.MAX_COOLDOWN_MINUTES)} دقيقة."
            ),
        )
        refused(
            raises(lambda: whatsapp.normalize({'enabled': 'yes'})),
            english='enabled must be true or false.',
            code='whatsapp.flag_not_boolean',
            values={'field': 'enabled'},
            arabic=f"قيمة {iso('enabled')} لازم تكون true أو false.",
        )
        refused(
            raises(lambda: whatsapp.normalize({'recipients': '12345'})),
            english=(
                "'12345' is not a phone number. Include the country code, for example 201234567890."
            ),
            code='whatsapp.number_invalid',
            values={'number': '12345'},
            arabic=f"«{iso('12345')}» ليس رقم هاتف. اكتب كود الدولة، مثال 201234567890.",
        )
        refused(
            raises(
                lambda: whatsapp.normalize(
                    {'recipients': ','.join(f'2010000000{i}' for i in range(11))}
                )
            ),
            english=f'Keep at most {whatsapp.MAX_RECIPIENTS} WhatsApp numbers.',
            code='whatsapp.too_many_numbers',
            values={'limit': whatsapp.MAX_RECIPIENTS},
            arabic=f"احتفظ بـ {iso(whatsapp.MAX_RECIPIENTS)} رقم واتساب كحد أقصى.",
        )
        refused(
            raises(lambda: management.normalize({'recipients': ['nurse.hospital']})),
            english="'nurse.hospital' does not look like an email address.",
            code='management.address_invalid',
            values={'address': 'nurse.hospital'},
            arabic=f"«{iso('nurse.hospital')}» لا يبدو عنوان بريد إلكتروني.",
        )
        refused(
            raises(
                lambda: management.normalize(
                    {'recipients': [f'person{i}@hospital.local' for i in range(21)]}
                )
            ),
            english=f'Keep it to {management.MAX_RECIPIENTS} recipients.',
            code='management.too_many_recipients',
            values={'limit': management.MAX_RECIPIENTS},
            arabic=f"احتفظ بـ {iso(management.MAX_RECIPIENTS)} مستلم كحد أقصى.",
        )
        refused(
            raises(lambda: digest.normalize({'timezone': 'Mars/Olympus'})),
            english='Mars/Olympus is not a time zone the server knows.',
            code='digest.unknown_timezone',
            values={'zone': 'Mars/Olympus'},
            arabic=f"{iso('Mars/Olympus')} ليس منطقة زمنية يعرفها الخادم.",
        )


def test_a_send_that_fails_says_so_in_arabic(app):
    with app.app_context():
        _mail_ready()
        refused(
            raises(lambda: alerts.send_test('admin', sender=failing('550 relay denied'))),
            english='The test message could not be sent: 550 relay denied',
            code='alerts.test_message_failed',
            values={'detail': '550 relay denied'},
            arabic=f"تعذّر إرسال رسالة الاختبار: {iso('550 relay denied')}",
        )
        digest.save({'enabled': True, 'hour': 7, 'timezone': 'Africa/Cairo', 'language': 'ar'}, 'admin')
        refused(
            raises(lambda: digest.send(sender=failing('550 relay denied'), force=True)),
            english='The morning note could not be sent: 550 relay denied',
            code='digest.morning_note_failed',
            values={'detail': '550 relay denied'},
            arabic=f"تعذّر إرسال ملاحظة الصباح: {iso('550 relay denied')}",
        )
        management.save(
            {'enabled': True, 'weekday': 0, 'hour': 8, 'recipients': ['it@hospital.local']}, 'admin'
        )
        refused(
            raises(lambda: management.send(sender=failing('550 relay denied'), force=True)),
            english='The summary could not be sent: 550 relay denied',
            code='management.summary_failed',
            values={'detail': '550 relay denied'},
            arabic=f"تعذّر إرسال الملخص: {iso('550 relay denied')}",
        )
        report.save({'enabled': True, 'weekday': 0, 'hour': 8, 'top_n': 10, 'language': 'ar'}, 'admin')
        refused(
            raises(lambda: report.send(sender=failing('550 relay denied'), force=True)),
            english='The report could not be sent: 550 relay denied',
            code='report.send_failed',
            values={'detail': '550 relay denied'},
            arabic=f"تعذّر إرسال التقرير: {iso('550 relay denied')}",
        )
