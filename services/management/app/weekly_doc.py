"""The weekly report as a document.

The weekly report has only ever been a plain-text email with a spreadsheet attached, so the hospital
never had anything to put in a file or hand to an auditor. This sets the same numbers as two pages:
what was protected and what went wrong on the first, who did what and what was reported on the
second. It reads in five minutes, which is what a weekly report is for.

The email is unchanged. This is the copy that can be printed, filed or attached.
"""

from . import printdoc
from .printdoc import esc

ACCENT = printdoc.PLUM

CSS = """
.wk .band { background: %(accent)s; color: #fff; padding: 12mm 16mm 9mm 16mm }
.wk .band .top { font-family: "Noto Kufi Arabic"; font-size: 8.5pt; opacity: .9 }
.wk .band h1 { font-size: 22pt; margin: 5mm 0 1mm 0; font-weight: 600 }
.wk .band .sub { font-size: 10.5pt; opacity: .95 }
.wk .body { padding: 9mm 16mm 0 16mm }
h3 { font-size: 11.5pt; margin: 7mm 0 2mm 0 }
h3 .hint { font-family: "Noto Naskh Arabic"; font-weight: 400; font-size: 9pt; color: #6d6a70 }
.tiles { display: flex; gap: 3mm; margin-bottom: 3mm }
.tiles > div { flex: 1; border: 1px solid #e4dfe3; border-radius: 2mm; padding: 3mm 3.5mm }
.tiles .k { font-family: "Noto Kufi Arabic"; font-size: 8pt; color: #6d6a70 }
.tiles .v { font-family: "Noto Kufi Arabic"; font-size: 14pt; margin-top: .8mm }
.tiles .v.bad { color: #8f1d33 }
.note { font-size: 9.5pt; color: #514e56; background: #fbfafb; border-right: 1mm solid %(accent)s;
        padding: 3mm 4mm; margin: 2mm 0 0 0 }
table { font-size: 8.6pt }
tbody td { padding: 1.1mm 1.8mm }
thead th { padding: 1.4mm 1.8mm }
"""


def _size(value):
    size = float(value or 0)
    for unit in ("بايت", "ك.ب", "م.ب", "ج.ب"):
        if size < 1024 or unit == "ج.ب":
            return f"{size:,.0f} {unit}" if unit == "بايت" else f"{size:,.1f} {unit}"
        size /= 1024
    return f"{size:,.1f} ج.ب"


def _n(value):
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return str(value)


def _period(data):
    return (
        f"<span class='num'>{esc(data.get('start'))}</span> إلى "
        f"<span class='num'>{esc(data.get('end'))}</span>"
    )


OUTCOMES = {"alerted": "أُنذر", "sent": "أُرسل", "failed": "فشل", "ok": "تم", "recorded": "مسجل"}


def _when(value):
    return str(value or "—")[:16].replace("T", " ")


def _page_one(data):
    protection = [
        ("عمليات استرجاع", _n(data.get("restored", 0))),
        ("مساحة محفوظة", _size(data.get("storage_bytes"))),
        ("ملفات محمية", _n(data.get("storage_files", 0))),
        ("حذف بموافقة", _n(data.get("deleted_approved", 0))),
    ]
    faults = [
        ("نسخ تعذّرت", _n(data.get("failed_copies", 0)), True),
        ("استرجاعات فشلت", _n(data.get("failed_restores", 0)), True),
        ("أجهزة صامتة", _n(data.get("silent_machines", 0)), True),
        ("مهام Veeam فاشلة", _n(data.get("veeam_failed", 0)), True),
    ]
    tiles = "".join(
        f"<div><div class='k'>{esc(label)}</div><div class='v{' bad' if bad and value.strip() not in ('0', '') else ''}'>{esc(value)}</div></div>"
        for label, value, bad in [(a, b, c) for a, b, c in faults]
    )
    top_deletes = data.get("top_deletes") or []
    delete_rows = [
        [
            str(row.get("owner") or "—"),
            str(row.get("files") or 0),
            str(row.get("events") or 0),
            str(row.get("device") or "—"),
            _when(row.get("last_seen")),
        ]
        for row in top_deletes
    ]
    return f"""
<section class="page wk">
  <div class="band">
    <div class="top">{esc(data.get('hospital') or 'مستشفى نيل الأمل')} · FileGuard</div>
    <h1>التقرير الأسبوعي</h1>
    <div class="sub">الفترة {_period(data)}</div>
  </div>
  <div class="body">
    {printdoc.strip([('نسخ محفوظة', _n(data.get('protected_versions', 0))),
                     ('استُرجعت', _n(data.get('restored', 0))),
                     ('تنبيهات', _n(len(data.get('burst_alerts') or []))),
                     ('أحداث ملفات', _n(data.get('allowed', 0) + data.get('observed', 0))),
                     ('أجهزة متصلة', f"{_n(data.get('online', 0))} من {_n(data.get('devices', 0))}")])}
    <h3>ما تحفظ وما تعطّل <span class="hint">— الأرقام من سجلات النظام نفسها</span></h3>
    {printdoc.tiles(protection)}
    <div class="tiles">{tiles}</div>
    <p class="note">النسخة التي تعذّر نسخها أو الاسترجاع منها لا تُحتسب ناجحة، والجهاز الصامت يظهر
    هنا حتى يعود. الأرقام التي تساوي صفراً تعني أن السجل لم يسجّل شيئاً، لا أن العمل لم يُطلب.</p>
    <h3>أكثر الحسابات حذفاً للملفات <span class="hint">— في الفترة</span></h3>
    {printdoc.table(('الحساب', 'ملفات', 'محاولات', 'الخادم', 'آخر مرة'), delete_rows,
                    widths=('52mm', '18mm', '20mm', '40mm', '34mm'), numeric=(1, 2),
                    title=None) if delete_rows else "<div class='empty'>لا محاولات حذف مسجلة في الفترة.</div>"}
  </div>
</section>"""


def _page_two(data):
    activity = [
        [str(row.get("actor") or "—"), str(row.get("actions") or 0), _when(row.get("last_seen"))]
        for row in (data.get("it_activity") or [])
    ]
    alerts = [
        [
            _when(row.get("ts")),
            str(row.get("device") or "—"),
            printdoc.latin(row.get("detail") or ""),
            str(row.get("file_count") or ""),
        ]
        for row in (data.get("burst_alerts") or [])
    ]
    owners = [
        [str(row.get("owner") or "—"), str(row.get("files") or 0), _size(row.get("bytes")),
         str(row.get("machines") or 0)]
        for row in (data.get("top_owners") or [])
    ]
    offline = [
        [_when(row.get("ts")), str(row.get("target") or "—"),
         OUTCOMES.get(str(row.get("outcome") or "").strip().lower(), str(row.get("outcome") or ""))]
        for row in (data.get("offline_events") or [])
    ]
    empty = "<div class='empty'>لا سجلات في الفترة.</div>"
    return f"""
<section class="page wk">
  <div class="head">
    <span class="chip">التفاصيل</span>
    <h2>من فعل ماذا، وما أُبلغ عنه</h2>
    <div class="ref">الفترة {_period(data)}</div>
  </div>
  <h3>نشاط تقنية المعلومات</h3>
  {printdoc.table(('المنفذ', 'الإجراءات', 'آخر مرة'), activity,
                  widths=('60mm', '24mm', '40mm'), numeric=(1,)) if activity else empty}
  <h3>التنبيهات الأمنية</h3>
  {printdoc.table(('الوقت', 'الخادم', 'الوصف', 'ملفات'), alerts,
                  widths=('32mm', '38mm', '78mm', '18mm'), numeric=(3,)) if alerts else empty}
  <h3>أكثر المالكين احتواءً للملفات</h3>
  {printdoc.table(('المالك', 'ملفات', 'الحجم', 'أجهزة'), owners,
                  widths=('60mm', '22mm', '28mm', '20mm'), numeric=(1, 2, 3)) if owners else empty}
  <h3>انقطاع الخوادم</h3>
  {printdoc.table(('الوقت', 'الخادم', 'النتيجة'), offline,
                  widths=('36mm', '70mm', '30mm')) if offline else empty}
</section>"""


def html(data):
    body = _page_one(data) + _page_two(data)
    title = f"التقرير الأسبوعي · {data.get('start')} — {data.get('end')}"
    return printdoc.document(
        title,
        body,
        printdoc.css(accent=ACCENT, footer="التقرير الأسبوعي  ·  مستشفى نيل الأمل") + (CSS % {"accent": ACCENT}),
    )


def build(data):
    """The weekly report as PDF bytes."""
    return printdoc.build_pdf(html(data))
