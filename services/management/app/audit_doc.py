"""The audit trail as a document: a register, day by day, with a summary page in front of it.

An auditor reads this the way they read a ledger: what day, who, from where, what they did, and what
came of it. So the register is grouped by day with the day's own header and count, the people and the
refusals are summarised on their own page, and every page carries the period so a page can never be
read out of context.

This is not the accreditation pack and does not try to look like it: it takes the shared page kit
(:mod:`printdoc`) and its own accent, and its own layout, because a ledger and an evidence pack are
different documents.
"""

from datetime import date, datetime

from . import printdoc
from .printdoc import esc, table

ACCENT = printdoc.TEAL

MONTHS = (
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
)
WEEKDAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")

OUTCOMES = {
    "allowed": "مسموح",
    "ok": "تم",
    "pass": "ناجح",
    "denied": "مرفوض",
    "refused": "مرفوض",
    "blocked": "محجوب",
    "failed": "فشل",
    "error": "خطأ",
    "pending": "قيد الانتظار",
}

HEADINGS = ("الوقت", "المنفذ", "الجهاز", "عنوان IP", "الإجراء", "على ماذا", "النتيجة")
WIDTHS = ("13mm", "40mm", "34mm", "24mm", "52mm", "78mm", "20mm")

NARROW = {
    "total": "إجمالي المدخلات",
    "people": "عدد المنفذين",
    "machines": "عدد الأجهزة",
    "refused": "مدخلات مرفوضة أو فاشلة",
}


def _plain(records):
    """Rows arrive as sqlite Row objects or as dicts; the layout only needs dicts."""
    return [record if isinstance(record, dict) else dict(record) for record in records]


def _outcome(value):
    return OUTCOMES.get(str(value or "").strip().lower(), str(value or ""))


def _stamp(value):
    """'2026-11-30T18:46:07Z' -> ('2026-11-30', '18:46'). Anything else is shown as it came."""
    text = str(value or "")
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return "", text
    return moment.date().isoformat(), moment.strftime("%H:%M")


def _day_label(day):
    try:
        moment = date.fromisoformat(day)
    except (TypeError, ValueError):
        return day
    return f"{WEEKDAYS[moment.weekday()]} {moment.day} {MONTHS[moment.month - 1]} {moment.year}"


def _grouped(records):
    days = []
    for record in records:
        day, clock = _stamp(record.get("ts"))
        if not days or days[-1][0] != day:
            days.append((day, []))
        days[-1][1].append((clock, record))
    return days


def _cover(records, start, end, days):
    period = f"{start or 'البداية'} ← {end or 'اليوم'}"
    counts = [
        ("الفترة", period),
        ("المدخلات", str(len(records))),
        ("الأيام", str(len(days))),
        ("الأشخاص", str(len({str(r.get('actor') or '') for r in records}))),
    ]
    tiles = "".join(
        f"<div><div class='k'>{esc(label)}</div><div class='v num'>{esc(value)}</div></div>"
        for label, value in counts
    )
    return f"""
<section class="page cover">
  <div class="band">
    <div class="brand">مستشفى نيل الأمل · FileGuard</div>
    <h1>سجل التدقيق</h1>
    <div class="sub">ما جرى على النظام في الفترة، مدخلاً مدخلاً</div>
  </div>
  <div class="body">
    <div class="tiles">{tiles}</div>
    <div class="note">
      <b>ما هذا السجل.</b> كل سطر مدخل واحد في سجل التدقيق: من فعلها، ومن أي جهاز، وما فعله، وعلى
      ماذا، وما كانت النتيجة. المدخلات مرتبة باليوم، ولكل يوم عنوانه وعدده.<br><br>
      <b>وكيف يُقرأ.</b> السجل لا يُعدَّل ولا يُحذف منه: ما ظهر هنا هو ما جرى. الصفحة التالية تلخّص
      الأرقام والأشخاص، ثم يبدأ السجل نفسه.
    </div>
    <div class="foot">أُعدّ من سجل التدقيق داخل FileGuard، بلا تعديل في المدخلات.</div>
  </div>
</section>"""


def _summary(records, days):
    actors, machines, outcomes = {}, {}, {}
    for record in records:
        actor = str(record.get("actor") or "—")
        actors[actor] = actors.get(actor, 0) + 1
        machine = str(record.get("source_machine") or "—")
        machines[machine] = machines.get(machine, 0) + 1
        outcomes[_outcome(record.get("outcome"))] = outcomes.get(_outcome(record.get("outcome")), 0) + 1
    top_actors = sorted(actors.items(), key=lambda item: -item[1])[:6]
    refused = sum(
        count
        for name, count in outcomes.items()
        if name in {"مرفوض", "فشل", "محجوب", "خطأ"}
    )
    strip = printdoc.strip(
        [
            ("إجمالي المدخلات", str(len(records))),
            ("عدد المنفذين", str(len(actors))),
            ("عدد الأجهزة", str(len(machines))),
            ("مرفوض أو فاشل", str(refused)),
            ("أيام مشمولة", str(len(days))),
        ]
    )
    actors_table = table(
        ("المنفذ", "المدخلات"),
        [[actor, str(count)] for actor, count in top_actors],
        widths=("70mm", "20mm"),
        numeric=(1,),
        bars=1,
        title="أكثر المنفذين نشاطاً",
    )
    outcome_table = table(
        ("النتيجة", "المدخلات"),
        [[name, str(count)] for name, count in sorted(outcomes.items(), key=lambda item: -item[1])],
        widths=("60mm", "20mm"),
        numeric=(1,),
        title="المدخلات حسب النتيجة",
    )
    day_table = table(
        ("اليوم", "المدخلات"),
        [[_day_label(day), str(len(items))] for day, items in days],
        widths=("70mm", "18mm"),
        numeric=(1,),
        bars=1,
        title="المدخلات حسب اليوم",
    )
    return f"""
<section class="page summary">
  <div class="head">
    <span class="chip">ملخص</span>
    <h2>ملخص الفترة</h2>
    <div class="ref">أرقام هذه الصفحة محسوبة من المدخلات نفسها، لا من مصدر آخر</div>
  </div>
  {strip}
  <div class="cols"><div>{actors_table}</div><div>{day_table}</div><div>{outcome_table}</div></div>
</section>"""


def _register(records, start, end):
    days = _grouped(records)
    if not days:
        return """
<section class="page">
  <div class="head"><span class="chip">السجل</span><h2>السجل</h2>
  <div class="ref">لا مدخلات في الفترة المحددة</div></div>
  <div class="empty">لا توجد مدخلات في هذه الفترة.</div>
</section>"""
    blocks = []
    for day, items in days:
        rows = []
        for clock, record in items:
            rows.append(
                [
                    clock,
                    str(record.get("actor") or ""),
                    str(record.get("source_machine") or ""),
                    str(record.get("source_ip") or ""),
                    printdoc.raw(f"<span class='code'>{esc(record.get('action'))}</span>"),
                    str(record.get("target") or ""),
                    _outcome(record.get("outcome")),
                ]
            )
        blocks.append(
            f'<div class="day">{esc(_day_label(day))} <span>· {len(items)} مدخل</span></div>'
            + table(HEADINGS, rows, widths=WIDTHS, numeric=(0, 3), title=None)
        )

    return f"""
<section class="page register">
  <div class="head">
    <span class="chip">السجل</span>
    <h2>السجل، يوماً بيوم</h2>
    <div class="ref">كل مدخل كما كُتب، بالترتيب الزمني · الفترة {esc(start or '—')} إلى {esc(end or '—')}</div>
  </div>
  {''.join(blocks)}
</section>"""


SUMMARY_CSS = """
.summary table { font-size: 8.2pt; }
.summary tbody td { padding: .8mm 1.6mm; line-height: 1.45; }
.summary thead th { padding: 1.2mm 1.6mm; }
.summary .tbl-title { margin: 0 0 1.5mm 0; font-size: 8.8pt; }
.summary .strip { margin-bottom: 3.5mm; }
.summary .strip .cell { padding: 2.2mm 2mm; }
.summary .strip .cell .v { font-size: 14pt; }
.summary .cols { gap: 4mm; }
.summary .cols + .cols { margin-top: 3.5mm; }
"""

REGISTER_CSS = """
.register table { font-size: 8.4pt; }
.register tbody td { padding: .9mm 1.6mm; line-height: 1.5; }
.register thead th { padding: 1.3mm 1.6mm; }
.register .day { margin: 3mm 0 1.5mm 0; padding: 1mm 3mm; }
"""


def html(records, start=None, end=None):
    records = _plain(records)
    days = _grouped(records)
    body = _cover(records, start, end, days) + _summary(records, days) + _register(records, start, end)
    title = f"سجل التدقيق · {start or ''} — {end or ''}".strip()
    return printdoc.document(
        title,
        body,
        printdoc.css(accent=ACCENT, footer="سجل التدقيق  ·  مستشفى نيل الأمل", landscape=True)
        + SUMMARY_CSS
        + REGISTER_CSS,
    )


def build(records, start=None, end=None):
    """The audit register as PDF bytes."""
    return printdoc.build_pdf(html(records, start, end))
