"""The OVR incident sheet as a one-page document.

A quality officer reads this page and files an OVR from it, so it is laid out in the order the
officer asks: what happened, where, when, who was told, what the system did about it, and then the
space to write the reference and the root cause. It is deliberately one page: a sheet that runs to a
second page stops being a sheet.

It prints what the record holds. Where a field is empty the page says so, in words, rather than
leaving a gap that reads as an omission.
"""

from . import printdoc
from .printdoc import esc, raw

ACCENT = printdoc.SLATE

KINDS = {
    "afterhours": "نشاط خارج ساعات العمل",
    "burst": "هجوم حذف متكرر",
    "sensitive": "ملف باسم حساس",
    "wipe": "نمط محو",
    "decoy": "ملف طعم",
    "offline": "انقطاع خادم",
    "exfil": "نقل بيانات إلى خارج الشبكة",
    "removable": "وسيط قابل للإزالة",
    "policy": "مخالفة سياسة",
}

STATES = {
    "cut": "مقطوعة",
    "restored": "أُعيدت",
    "disabled": "معطّل",
    "enabled": "مُفعّل",
    "unchanged": "كما هو",
    "none": "لا يوجد",
    "not attempted": "لم تُحاول",
    "pending": "قيد الانتظار",
}

CSS = """
.sheet .band { background: %(accent)s; color: #fff; padding: 10mm 14mm 8mm 14mm; }
.sheet .band .top { display: flex; justify-content: space-between; font-family: "Noto Kufi Arabic";
                    font-size: 8.5pt; opacity: .92 }
.sheet .band h1 { font-size: 20pt; margin: 4mm 0 1mm 0; font-weight: 600 }
.sheet .band .sub { font-size: 10pt; opacity: .95 }
.sheet .body { padding: 8mm 14mm 0 14mm }
.facts { display: flex; flex-wrap: wrap; margin-bottom: 5mm }
.facts .f { width: 33.3%%; padding: 2mm 0 3mm 0 }
.facts .f.wide { width: 100%% }
.facts .k { font-family: "Noto Kufi Arabic"; font-size: 7.5pt; color: #6d6a70; margin-bottom: .8mm }
.facts .v { font-size: 10pt }
.facts .v.big { font-size: 11.5pt; line-height: 1.7 }
.facts .v .num, .ovr .v .num { display: inline }
.ovr { border: 1.2mm solid %(accent)s; border-radius: 2mm; padding: 4mm 5mm; margin: 2mm 0 6mm 0;
       display: flex; justify-content: space-between; align-items: center }
.ovr .k { font-family: "Noto Kufi Arabic"; font-size: 9pt; color: %(accent)s }
.ovr .v { font-size: 13pt; font-family: "Noto Kufi Arabic" }
.ovr .v.ovr-empty { color: #8b8790; font-size: 10.5pt }
h3 { font-size: 11pt; margin: 5mm 0 2mm 0 }
.note { font-size: 9.5pt; color: #514e56; background: #fbfafb; border-radius: 2mm; padding: 3.5mm 4mm }
.lines div { border-bottom: 1px solid #cfc9d0; height: 8mm }
.sign { display: flex; gap: 6mm; margin-top: 10mm }
.sign div { flex: 1; border-top: 1px solid #1b1a1d; padding-top: 2mm; font-size: 8.5pt; color: #6d6a70 }
.small { font-size: 7.5pt; color: #8b8790; margin-top: 6mm }
"""


def _state(value):
    return STATES.get(str(value or "").strip().lower(), str(value or ""))


def _is_ascii(text):
    return all(ord(character) < 128 for character in str(text))


def _val(value):
    """Latin text and timestamps keep their own direction; Arabic runs right to left as it should."""
    text = str(value if value is not None else "")
    if _is_ascii(text):
        return raw(f"<span class='num'>{esc(text)}</span>")
    return esc(text)


def _when(value):
    return str(value or "—")[:16].replace("T", " ")


def html(payload):
    alert = payload["alert"]
    drill = bool(alert.get("drill"))
    kind = KINDS.get(str(alert.get("kind") or "").strip().lower(), str(alert.get("kind") or ""))
    reference = str(alert.get("ovr_ref") or "").strip()
    responses = payload.get("responses") or []
    facts = [
        ("الوقت (UTC)", _when(alert.get("ts"))),
        ("الخادم", alert.get("device") or "—"),
        ("نوع الحادث", kind or "—"),
        ("أُبلغ", str(alert.get("notified") or "لا شيء مسجل")),
        (
            "أقرّ به",
            (
                f"{alert.get('acknowledged_by')} · {_when(alert.get('acknowledged_at'))}"
                if alert.get("acknowledged_by")
                else "لم يُقرّ به بعد"
            ),
        ),
        ("رقم التنبيه", f"#{alert.get('id')}"),
    ]
    facts_html = "".join(
        f"<div class='f'><div class='k'>{esc(label)}</div><div class='v'>{_val(value)}</div></div>"
        for label, value in facts
    )
    what = str(alert.get("detail") or "لا وصف مسجل لهذا الحادث.")
    if responses:
        rows = "".join(
            "<tr>"
            f"<td>{_val(_when(row.get('ts')))}</td>"
            f"<td>{esc(row.get('account') or '—')}</td>"
            f"<td>{esc(_state(row.get('smb_state')))}</td>"
            f"<td>{esc(_state(row.get('ad_state')))}</td>"
            "</tr>"
            for row in responses
        )
        done = (
            "<table><thead><tr><th>الوقت</th><th>الحساب</th><th>الجلسات</th>"
            f"<th>الحساب في AD</th></tr></thead><tbody>{rows}</tbody></table>"
        )
    else:
        done = (
            "<div class='note'>لم تُسجَّل استجابة تلقائية حول هذا الحادث. يُكتب هنا ما فعله شخص "
            "بالتحديد، ومتى.</div>"
        )
    ref_html = (
        f"<div class='v'>{esc(reference)}</div>"
        if reference
        else "<div class='v ovr-empty'>لم يُدخل بعد — يُكتب هنا رقم OVR الذي تعطيه إدارة الجودة</div>"
    )
    body = f"""
<section class="page sheet">
  <div class="band">
    <div class="top"><span>{esc(payload.get('hospital') or '')}</span>
      <span>{'تجربة على ملفات طعم — ليست حادثاً حقيقياً' if drill else 'حادث حقيقي'}</span></div>
    <h1>تقرير حادث أمني</h1>
    <div class="sub">يُقدَّم إلى إدارة الجودة لفتح تقرير OVR · طُبع من سجل FileGuard في
      {esc(payload.get('generated') or '')} UTC</div>
  </div>
  <div class="body">
    <div class="facts">{facts_html}
      <div class="f wide"><div class="k">ما حدث</div><div class="v big">{_val(what)}</div></div>
    </div>
    <div class="ovr"><div class="k">مرجع OVR</div>{ref_html}</div>
    <h3>ما تم تنفيذه</h3>
    {done}
    <h3>السبب الجذري والإجراء المتخذ</h3>
    <div class="lines"><div></div><div></div><div></div></div>
    <div class="sign">
      <div>الاسم</div><div>الوظيفة</div><div>التاريخ والتوقيع</div>
    </div>
    <div class="small">طُبع من سجل FileGuard. يذكر ما سجّله النظام، لا سبب ما حدث؛ والسبب الجذري
      يُكتب بخط اليد أعلاه.</div>
  </div>
</section>"""
    title = f"تقرير حادث أمني · #{alert.get('id')} · {alert.get('device') or ''}"
    return printdoc.document(
        title,
        body,
        printdoc.css(accent=ACCENT, footer="تقرير حادث أمني · مستشفى نيل الأمل")
        + (CSS % {"accent": ACCENT}),
    )


def build(payload):
    """The incident sheet as PDF bytes."""
    return printdoc.build_pdf(html(payload))
