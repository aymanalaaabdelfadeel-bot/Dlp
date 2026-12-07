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


# Codes a shared helper raises: the code is chosen by the caller, so the literal sits beside the
# call instead of inside the raise. Each one is still checked for a literal in the source below.
CALLER_CHOSEN = {
    "audit_export.start_not_a_date",
    "audit_export.start_not_real",
    "audit_export.end_not_a_date",
    "audit_export.end_not_real",
    "signals.extensions_not_a_list",
    "signals.extensions_not_text",
    "signals.processes_not_a_list",
    "signals.processes_not_text",
    "usage_settings.interval_not_whole",
    "usage_settings.interval_out_of_range",
    "usage_settings.start_hour_not_whole",
    "usage_settings.start_hour_out_of_range",
}


def test_every_code_the_api_can_send_has_arabic():
    """A code with no Arabic would fall back to English on a screen that is otherwise Arabic."""
    pattern = re.compile(r'refusals\.(?:Refusal|refused)\(\s*"([a-z0-9_.]+)"')
    sent = set()
    source = ""
    for path in SOURCES.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        source += text
        sent.update(pattern.findall(text))
    assert sent, "no refusal codes found: the pattern or the conversion is wrong"
    for code in CALLER_CHOSEN:
        assert f'"{code}"' in source, code
    sent |= CALLER_CHOSEN
    assert sorted(sent - set(TEMPLATES)) == []
    assert sorted(set(TEMPLATES) - sent) == [], "Arabic for a code nothing sends"


def test_every_template_fills_from_the_values_its_code_carries():
    """A template asking for a value its refusal never sends would fall back to English."""
    sample = {
        "account": "ahmed", "action": "Delete", "address": "nurse@hospital.local",
        "detail": "550 relay denied", "event_id": 4663, "field": "enabled", "folder": "\\\\srv01\\\\HR",
        "group": "CN=IT,DC=hospital,DC=local", "high": 500, "limit": 20, "low": 1,
        "machine": "HOSP-PC01", "number": "201234567890", "owner": "ahmed",
        "path": "\\\\srv01\\\\Records", "pattern": ".*lock", "role": "approver",
        "setting": "pol_delete", "standard": "IMT.05", "username": "ahmed", "value": ".docx",
        "zone": "Mars/Olympus",
    }
    for code, template in TEMPLATES.items():
        names = re.findall(r"\{([a-z_]+)\}", template)
        sentence = render(code, {name: sample[name] for name in names})
        assert "{" not in sentence and "}" not in sentence, code
        assert re.search(r"[\u0600-\u06FF]", sentence), code


def test_templates_are_arabic_and_hold_no_english_sentence():
    for code, template in TEMPLATES.items():
        assert re.search(r"[\u0600-\u06FF]", template), code
        text = re.sub(r"\{[a-z_]+\}", "", template)
        runs = re.findall(r"[A-Za-z]+(?:[ -][A-Za-z]+)*", text)
        # A path example or a protocol name is fine; a whole English sentence is not.
        assert all(len(run.split()) <= 2 for run in runs), (code, runs)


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


# ---------- the same, through the console endpoints ----------


@pytest.mark.parametrize(
    "path, payload, code, english",
    [
        (
            "/alerts",
            {"recipients": "it@hospital.local, nurse@"},
            "alerts.address_invalid",
            "'nurse@' is not an email address.",
        ),
        (
            "/management",
            {"recipients": ["nurse.hospital"]},
            "management.address_invalid",
            "'nurse.hospital' does not look like an email address.",
        ),
        (
            "/digest",
            {"timezone": "Mars/Olympus"},
            "digest.unknown_timezone",
            "Mars/Olympus is not a time zone the server knows.",
        ),
        (
            "/settings",
            {"approval_minutes": 30, "pol_delete": "maybe"},
            "console.invalid_setting",
            "Invalid setting: pol_delete",
        ),
    ],
)
def test_an_endpoint_answers_with_the_code_and_the_values(client, path, payload, code, english):
    headers = authenticated(client)
    response = client.post(f"/api/console{path}", json=payload, headers=headers)
    assert response.status_code == 400
    body = response.json
    assert body["error"] == english
    assert body["error_code"] == code
    assert re.search(r"[\u0600-\u06FF]", render(code, body["error_values"]))


def test_the_audit_export_refuses_a_date_it_cannot_read(client):
    authenticated(client)
    response = client.get("/api/console/audit/export?from=not-a-date&format=csv")
    assert response.status_code == 400
    body = response.json
    assert body["error"] == "The start date must be a date, for example 2026-11-30."
    assert body["error_code"] == "audit_export.start_not_a_date"
    assert body["error_values"] == {}
    assert render("audit_export.start_not_a_date", {}) == (
        "تاريخ البداية لازم يكون تاريخًا، مثال 2026-11-30."
    )
