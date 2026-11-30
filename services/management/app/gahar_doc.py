"""The GAHAR evidence pack, set as a document rather than filled into a form.

The pack is read by a surveyor and by the quality manager who signs it, so it is Arabic first: Arabic
headings, Arabic narrative and Arabic labels, with GAHAR's own standard wording kept in English and
set left to right, because that is the sentence the surveyor is checking against the handbook.

The rendering is HTML and CSS printed by WeasyPrint, which shapes Arabic through Pango and embeds
the fonts in the file, so the text stays readable and selectable on any machine. Each kind of
evidence gets the layout its content asks for: activity counts as a strip of numbers over a ranked
table, records as tiles over a dated table, incidents as cards, tests as a checklist. The cover, the
contents page and the closing page are their own designs.

Nothing here claims a standard is met. The pack prints what was recorded; the judgement is the
surveyor's.
"""

import os
from html import escape

HERE = os.path.dirname(os.path.abspath(__file__))
LOGO_PATH = os.path.join(HERE, "static", "brand", "nile-of-hope.jpg")

# The hospital's magenta, the same accent the console uses.
ACCENT = "#991a5f"

TITLES = {
    "IMT.05": "سرية وأمن البيانات والمعلومات",
    "IMT.06": "حماية السجلات الطبية من الفقد والتلف والعبث والوصول غير المصرح به",
    "IMT.07": "الاحتفاظ بالسجلات والبيانات وفقاً للقوانين واللوائح",
    "IMT.08": "إدارة السجل الطبي بما يضمن فعاليته",
    "IMT.10": "تخطيط تقنية المعلومات الصحية واختبارها وفاعليتها",
    "IMT.11": "الاستجابة لتعطل الأنظمة واختبارها وتقييمها",
    "IMT.12": "عملية النسخ الاحتياطي: محددة ومجدولة ومراجعة",
    "QPI.08": "تجميع البيانات وتحليلها والتحقق منها",
    "QPI.10": "نظام الإبلاغ عن الحوادث",
    "QPI.11": "تعريف الأحداث الجسيمة والإبلاغ عنها والتحقيق فيها",
}

LABELS = {
    "File events recorded": "أحداث الملفات المسجلة",
    "Accounts seen": "الحسابات التي ظهرت",
    "After-hours alerts": "تنبيهات خارج ساعات العمل",
    "Sensitive-name alerts": "تنبيهات أسماء حساسة",
    "Removable-media alerts": "تنبيهات وسائط قابلة للإزالة",
    "Versions kept": "نسخ محفوظة",
    "Restores performed": "عمليات استرجاع منفذة",
    "Burst alerts": "تنبيهات هجمات متكررة",
    "Wipe-shape alerts": "تنبيهات نمط محو",
    "Decoy files planted": "ملفات طُعم مزروعة",
    "Retention": "مدة الاحتفاظ",
    "Approved deletions": "حذف معتمد",
    "Deletions refused": "حذف مرفوض",
    "Recovery storage": "مساحة الاسترجاع",
    "File events in the period": "أحداث الملفات في الفترة",
    "Distinct files touched": "ملفات مختلفة جرى التعامل معها",
    "Tests run": "اختبارات منفذة",
    "Passed": "ناجحة",
    "Last test": "آخر اختبار",
    "Machines reporting now": "أجهزة تُبلّغ الآن",
    "Machines registered": "أجهزة مسجلة",
    "Offline alerts": "تنبيهات انقطاع",
    "Recoveries recorded": "عمليات استرجاع مسجلة",
    "Fire drills run": "تجارب إنذار منفذة",
    "Restores that failed": "عمليات استرجاع فاشلة",
    "Copies that failed": "نسخ فاشلة",
    "Machines silent now": "أجهزة صامتة الآن",
    "Restore verifications": "تحققات الاسترجاع",
    "Alerts in the period": "تنبيهات في الفترة",
    "Acknowledged": "تم الإقرار بها",
    "File events aggregated": "أحداث ملفات مجمعة",
    "Security alerts recorded": "تنبيهات أمنية مسجلة",
    "Automatic responses": "استجابات تلقائية",
    "Confirmed bursts": "هجمات مؤكدة",
}

HEADINGS = {
    "ACCOUNT": "الحساب",
    "EVENTS": "الأحداث",
    "SERVER": "الخادم",
    "DECOY FILE": "ملف الطعم",
    "STATE": "الحالة",
    "WHEN (UTC)": "الوقت (UTC)",
    "PATH": "المسار",
    "APPROVED BY": "اعتمده",
    "REASON": "السبب",
    "ACTION": "الإجراء",
    "RUN BY": "نفّذه",
    "FILES": "الملفات",
    "DETECTED": "ما تم اكتشافه",
    "RESULT": "النتيجة",
    "LAST SEEN (UTC)": "آخر ظهور (UTC)",
    "FILE": "الملف",
    "NOTE": "ملاحظة",
    "WHAT": "الوصف",
    "NOTIFIED": "أُبلغ",
    "OVR": "مرجع OVR",
    "SESSIONS": "الجلسات",
    "DIRECTORY": "المجلد",
    "WHAT RAN": "ما نُفِّذ",
    "SCOPE": "النطاق",
}

TABLE_TITLES = {
    "WHO ACTUALLY ACCESSED FILES (TOP 8)": "من وصل فعلياً إلى الملفات (الأعلى تكراراً)",
    "DECOY FILES ON THE FILE SERVERS": "ملفات الطعم على خوادم الملفات",
    "DELETIONS APPROVED IN THIS PERIOD": "عمليات الحذف المعتمدة في الفترة",
    "MOVEMENT BY ACTION": "حركة الملفات حسب الإجراء",
    "TESTS RUN IN THIS PERIOD": "الاختبارات المنفذة في الفترة",
    "SERVER HEARTBEATS NOW": "نبضات الخوادم الآن",
    "RECENT RESTORES": "أحدث عمليات الاسترجاع",
    "ACTIVITY BY SERVER": "النشاط حسب الخادم",
    "INCIDENT RECORD": "سجل الحوادث",
    "RESPONSES TAKEN": "الاستجابات المتخذة",
}

KINDS = {
    "afterhours": "نشاط خارج ساعات العمل",
    "burst": "هجوم حذف متكرر",
    "sensitive": "ملف باسم حساس",
    "wipe": "نمط محو",
    "decoy": "ملف طعم",
    "offline": "انقطاع خادم",
    "exfil": "نقل بيانات إلى خارج الشبكة",
}

VALUES = {
    "allowed": "مسموح",
    "pass": "ناجح",
    "passed": "ناجح",
    "fail": "فاشل",
    "failed": "فاشل",
    "not run": "لم يُنفَّذ",
    "ok": "سليم",
    "online": "متصل",
    "offline": "غير متصل",
    "planted": "مزروع",
    "captured": "محفوظ",
    "approved": "معتمد",
    "restored": "مُسترجع",
    "yes": "نعم",
    "no": "لا",
    "not filed": "لم يُفتح",
    "none": "لا يوجد",
}

# How each standard's evidence is laid out. The content decides the shape: counts read as a strip of
# numbers, dated records as a table, incidents as cards, tests as a checklist.
VARIANTS = {
    "IMT.05": "activity",
    "IMT.06": "record",
    "IMT.07": "record",
    "IMT.08": "activity",
    "IMT.10": "tests",
    "IMT.11": "record",
    "IMT.12": "record",
    "QPI.08": "activity",
    "QPI.10": "incident",
    "QPI.11": "incident",
}

NARRATIVE = {
    "IMT.05": "الصفحة تعرض حجم الوصول إلى الملفات في الفترة، ومن وصل إليها فعلاً، وما نبّه النظام إليه. "
    "العمود الأول هو ما سجّله وكيل FileGuard على الخادم لكل عملية فتح أو تعديل أو حذف.",
    "IMT.06": "الصفحة تعرض طبقة الحماية التي تحفظ نسخة من كل ملف قبل تغييره، وملفات الطعم التي تكشف "
    "الهجوم قبل أن ينتشر. عدد النسخ المحفوظة هو ما يمكن الاسترجاع منه فعلاً، لا ما وُعد به.",
    "IMT.07": "الصفحة تعرض ما احتُفظ به من نسخ، وما حُذف بموافقة موثّقة: من اعتمد الحذف، ولماذا، وإلى أي "
    "تاريخ. ما رُفض حذفه يظهر أيضاً، لأن الرفض جزء من الضابط.",
    "IMT.08": "الصفحة تعرض حركة السجل على الخوادم: من تعامل مع أي ملف، وأي إجراء، وفي أي وقت. هذا هو "
    "المكافئ الإلكتروني لسجل تداول الملف الورقي، وكل صف فيه قابل للتتبع إلى الحدث الأصلي.",
    "IMT.10": "الصفحة تعرض الاختبارات التي نُفّذت على النظام في الفترة، ونتيجة كل اختبار. الاختبار الذي "
    "لم يُنفّذ يظهر كاختبار لم يُنفّذ، ولا يُحتسب ناجحاً.",
    "IMT.11": "الصفحة تعرض حالة الاتصال بالخوادم الآن، وما سُجّل من انقطاعات، وما نُفّذ من تجارب على "
    "سلسلة الإنذار. الانقطاع الذي لم يُسجّل هو فجوة في الرصد، لا دليل على السلامة.",
    "IMT.12": "الصفحة تعرض عمليات الاسترجاع الفعلية من مستودع الاسترجاع، وما فشل منها، وما تعذّر نسخه. "
    "نسخة احتياطية لم تُسترجع ولو مرة تبقى وعداً، لا دليلاً.",
    "QPI.08": "الصفحة تعرض الأرقام المجمّعة التي بُني عليها التحليل: التنبيهات، والإقرار بها، وتوزيع "
    "النشاط على الخوادم، في صورة قابلة للمراجعة والتحقق.",
    "QPI.10": "الصفحة تعرض سجل الحوادث الأمنية كما سُجّلت: ماذا حدث، وعلى أي خادم، ومن أُبلغ، ومرجع OVR "
    "إن كان قد فُتح. كل حادث يظهر في سطر واحد مستقل.",
    "QPI.11": "الصفحة تعرض الحوادث الجسيمة المؤكدة، والاستجابة التلقائية التي اتُخذت لكل واحدة: الحساب، "
    "والخادم، والجلسات التي قُطعت، والمجلد الذي عُزل.",
}

TEST_TITLES = {
    "Restore verification": "التحقق من الاسترجاع",
    "Alarm chain (fire drill)": "سلسلة الإنذار (تجربة)",
}
TEST_WHAT = {
    "Restore verification": "تُستَرجع نسخة محفوظة إلى مجلد تحقق على خادم الملفات، وتُسجَّل النتيجة هنا. "
    "النسخة التي لم تُسترجع قط تبقى وعداً لا دليلاً.",
    "Alarm chain (fire drill)": "الكشف عند الحد، والتنبيه، والبريد، وقرار الاستجابة، تُنفَّذ على ملفات "
    "طعم على جهاز تجربة، فلا يُمس ملف حقيقي ولا حساب حقيقي.",
}

CSS = """
@page {
  size: A4;
  margin: 17mm 15mm 19mm 15mm;
  @bottom-left {
    content: "حزمة أدلة GAHAR  ·  مستشفى نيل الأمل";
    font-family: "Noto Kufi Arabic"; font-size: 7.5pt; color: #8b8790;
  }
  @bottom-right {
    content: counter(page) " من " counter(pages);
    font-family: "Noto Kufi Arabic"; font-size: 7.5pt; color: #8b8790;
  }
}
@page cover { margin: 0; @bottom-left { content: "" } @bottom-right { content: "" } }

html { font-family: "Noto Naskh Arabic"; color: #1b1a1d; }
body { margin: 0; direction: rtl; font-size: 10.5pt; line-height: 1.95; }
h1, h2, h3, h4, .kufi { font-family: "Noto Kufi Arabic"; font-weight: 500; line-height: 1.6; }
.ltr { direction: ltr; unicode-bidi: isolate; text-align: left; }
.num { font-variant-numeric: tabular-nums; direction: ltr; unicode-bidi: isolate; }
.page { page-break-after: always; }
.page:last-child { page-break-after: auto; }

/* cover */
.cover { page: cover; height: 297mm; position: relative; }
.cover .band { background: #991a5f; color: #fff; padding: 26mm 20mm 14mm 20mm; }
.cover .brand { font-family: "Noto Kufi Arabic"; font-size: 10pt; letter-spacing: .5pt; opacity: .9 }
.cover h1 { font-size: 27pt; margin: 10mm 0 3mm 0; font-weight: 600; }
.cover .sub { font-size: 12pt; opacity: .95 }
.cover .body { padding: 14mm 20mm 0 20mm }
.cover .period { display: flex; gap: 6mm; margin-bottom: 10mm }
.cover .period > div { flex: 1; border: 1px solid #e4dfe3; border-radius: 3mm; padding: 5mm }
.cover .period .k { font-size: 8.5pt; color: #6d6a70; font-family: "Noto Kufi Arabic" }
.cover .period .v { font-size: 11pt; margin-top: 1mm; direction: ltr; text-align: right;
                    white-space: nowrap }
.cover .note { background: #faf5f8; border-right: 1.2mm solid #991a5f; padding: 6mm 7mm; font-size: 10pt }
.cover .note b { font-family: "Noto Kufi Arabic"; font-weight: 500 }
.cover .foot { position: absolute; left: 20mm; right: 58mm; bottom: 26mm; padding-top: 4mm;
                border-top: 1px solid #e4dfe3; font-size: 9pt; color: #6d6a70; }
.cover .mark { position: absolute; right: 20mm; bottom: 18mm; width: 26mm; }
.cover .mark img { width: 100%; }

/* section head shared by the standard pages */
.head { border-bottom: 1px solid #e4dfe3; padding-bottom: 3.5mm; margin-bottom: 4.5mm }
.chip { display: inline-block; background: #991a5f; color: #fff; font-family: "Noto Kufi Arabic";
        font-size: 9pt; padding: 1mm 3mm; border-radius: 1.5mm; direction: ltr }
.head h2 { font-size: 15pt; margin: 3mm 0 1mm 0; font-weight: 600 }
.head .ref { font-size: 9pt; color: #6d6a70; font-family: "Noto Kufi Arabic" }

.ask { border: 1px solid #e4dfe3; border-radius: 2.5mm; padding: 3.5mm 4.5mm; margin-bottom: 4mm;
       background: #fcfcfd }
.ask .label { font-family: "Noto Kufi Arabic"; font-size: 8pt; color: #6d6a70; margin-bottom: 1mm }
.ask p { margin: 0; font-size: 10pt; font-family: "Noto Sans Arabic"; }

.narrative { font-size: 10pt; line-height: 1.8; margin: 0 0 4.5mm 0; color: #333136 }
.src { direction: ltr; text-align: left; font-family: "Noto Sans Arabic"; font-size: 8pt;
       line-height: 1.5; color: #6d6a70; word-wrap: break-word; margin: 4mm 0 0 0 }
.src-label { font-family: "Noto Kufi Arabic"; font-size: 8pt; color: #6d6a70; margin: 4mm 0 1mm 0 }

/* metric strip: activity pages */
.strip { display: flex; gap: 2.5mm; margin-bottom: 5mm }
.strip .cell { flex: 1; background: #faf5f8; border-radius: 2mm; padding: 3.5mm 3mm; text-align: center }
.strip .cell .v { font-family: "Noto Kufi Arabic"; font-size: 17pt; color: #991a5f; line-height: 1.2 }
.strip .cell .k { font-size: 8pt; color: #514e56; margin-top: 1.5mm }

/* tiles: record pages */
.tiles { display: flex; flex-wrap: wrap; gap: 2.5mm; margin-bottom: 5mm }
.tiles .tile { width: 31.5%; border: 1px solid #e4dfe3; border-radius: 2mm; padding: 3mm 3.5mm }
.tiles .tile .k { font-size: 8.5pt; color: #6d6a70; font-family: "Noto Kufi Arabic" }
.tiles .tile .v { font-family: "Noto Kufi Arabic"; font-size: 15pt; margin-top: 1mm }

/* tables */
.tbl-title { font-family: "Noto Kufi Arabic"; font-size: 9.5pt; color: #514e56; margin: 0 0 2mm 0 }
table { width: 100%; border-collapse: collapse; font-size: 9.5pt }
thead th { font-family: "Noto Kufi Arabic"; font-weight: 500; font-size: 8.5pt; color: #fff;
           background: #991a5f; padding: 2mm 2.5mm; text-align: right }
tbody td { padding: 1.7mm 2.5mm; border-bottom: 1px solid #eceaee; vertical-align: top }
tbody tr:nth-child(even) td { background: #fbfafb }
td.n, th.n { text-align: left }
.bar { height: 2mm; background: #f0dfe8; border-radius: 1mm; margin-top: 1mm }
.bar span { display: block; height: 2mm; background: #991a5f; border-radius: 1mm }
.empty { border: 1px dashed #d9d4da; border-radius: 2mm; padding: 6mm; text-align: center;
         color: #6d6a70; font-size: 9.5pt }

/* incident cards */
.cards { display: flex; flex-direction: column; gap: 3mm }
.card { border: 1px solid #e4dfe3; border-radius: 2mm; padding: 3.5mm 4mm }
.card .top { display: flex; justify-content: space-between; font-size: 9pt; color: #6d6a70 }
.card .what { font-size: 10.5pt; margin: 1mm 0 1.5mm 0 }
.card .meta { font-size: 8.5pt; color: #514e56 }
.card .meta span { margin-left: 5mm }

/* checklist */
.check { display: flex; flex-direction: column; gap: 3mm }
.check .row { border: 1px solid #e4dfe3; border-radius: 2mm; padding: 4mm }
.check .row .name { font-family: "Noto Kufi Arabic"; font-size: 11pt; margin-bottom: 1mm }
.check .row .what { font-size: 9.5pt; color: #514e56; margin-bottom: 2mm }
.check .row .counts { font-size: 9pt; color: #333136 }
.pill { display: inline-block; font-family: "Noto Kufi Arabic"; font-size: 8pt; padding: .6mm 2.5mm;
        border-radius: 4mm; background: #f1eef2; color: #514e56 }
.pill.ok { background: #e6f4ec; color: #1d6b41 }
.pill.bad { background: #fbe9ec; color: #8f1d33 }

/* contents */
.toc h2 { font-size: 18pt; margin: 0 0 2mm 0 }
.toc .lead { color: #514e56; font-size: 10pt; margin-bottom: 8mm }
.toc table { font-size: 10pt }
.toc td { padding: 2.5mm 2mm; border-bottom: 1px solid #eceaee }
.toc .id { font-family: "Noto Kufi Arabic"; font-size: 9pt; color: #991a5f; width: 22mm; direction: ltr }
.toc .pg { width: 12mm; text-align: left; color: #6d6a70 }

/* closing */
.closing h2 { font-size: 18pt; margin: 0 0 5mm 0 }
.closing h3 { font-size: 11pt; margin: 5mm 0 1.5mm 0 }
.closing p { margin: 0 0 2.5mm 0; font-size: 10pt; line-height: 1.8 }
.codes { display: flex; flex-wrap: wrap; gap: 2mm }
.codes span { font-family: "Noto Kufi Arabic"; font-size: 8.5pt; border: 1px solid #e4dfe3;
              border-radius: 1.5mm; padding: 1mm 2.5mm; direction: ltr }
.sign { display: flex; gap: 6mm; margin-top: 8mm }
.sign div { flex: 1; border-top: 1px solid #1b1a1d; padding-top: 2mm; font-size: 9pt; color: #6d6a70 }
"""


def _t(value, table=None):
    """Arabic for a known string, and the string itself when it is a name, path or date."""
    return (table or {}).get(value, value)


def _table_title(title):
    import re

    text = title
    for english, arabic in TABLE_TITLES.items():
        if text.startswith(english):
            text = arabic + text[len(english):]
    text = re.sub(r"\(MOST RECENT (\d+)\)", lambda m: f"(أحدث {m.group(1)})", text)
    text = re.sub(r"\(TOP (\d+)\)", lambda m: f"(الأعلى {m.group(1)})", text)
    text = re.sub(r"\((\d+) requests? in the period\)", lambda m: f"({m.group(1)} طلب في الفترة)", text)
    return text


def _value(value):
    text = str(value)
    lowered = text.strip().lower()
    if lowered in VALUES:
        return VALUES[lowered]
    if lowered in KINDS:
        return KINDS[lowered]
    import re

    decoys = re.search(r"(\d+)\s+decoy files", lowered) or re.search(r"decoy files\s+(\d+)", lowered)
    if decoys:
        return f"ملفات طعم: {decoys.group(1)}"
    for english, arabic in TEST_TITLES.items():
        if english.lower() == lowered:
            return arabic
    if lowered.startswith("ovr not filed"):
        return "مرجع OVR: لم يُفتح"
    return text


def _is_number(value):
    text = str(value).replace(",", "").strip()
    return text.replace(".", "", 1).isdigit()


def _num(value):
    if not _is_number(value):
        return escape(str(value))
    return f'<span class="num">{escape(str(value))}</span>'


def _logo_uri():
    try:
        import base64

        with open(LOGO_PATH, "rb") as handle:
            return "data:image/jpeg;base64," + base64.b64encode(handle.read()).decode()
    except OSError:
        return ""


def _cover(data, standards):
    period_from = data["since"][:10]
    generated = data["generated"]
    mark = _logo_uri()
    mark_html = f'<div class="mark"><img src="{mark}"></div>' if mark else ""
    return f"""
<section class="page cover">
  <div class="band">
    <div class="brand">{escape(data['hospital'])}</div>
    <h1>حزمة أدلة الاعتماد</h1>
    <div class="sub">GAHAR · الهيئة العامة للاعتماد والرقابة الصحية</div>
  </div>
  <div class="body">
    <div class="period">
      <div><div class="k">الفترة المشمولة</div><div class="v num">{escape(period_from)}<span style="color:#8b8790"> ← </span>{escape(generated[:10])}</div></div>
      <div><div class="k">عدد الأيام</div><div class="v num">{data['days']}</div></div>
      <div><div class="k">المعايير</div><div class="v num">{len(standards)}</div></div>
    </div>
    <div class="note">
      <b>ما هذه الحزمة.</b> تعرض ما سجّله FileGuard على خوادم ملفات المستشفى في الفترة أعلاه، معياراً
      بمعيار، بالترتيب الوارد في دليل GAHAR. كل صفحة تذكر المعيار، وتقتبس ما يطلبه بنصه الإنجليزي،
      وتطبع الأرقام والسجل الذي يقع خلفها، وتذكر مرجع السياسة الداخلية حيث وُجد.<br><br>
      <b>وما ليست.</b> لا تقول هذه الحزمة إن أي معيار قد تحقق. السجل هو الدليل، والحكم لديّة المراجع.
      وحيث يطلب المعيار ما لا يستطيع FileGuard إظهاره، تقول صفحة الختام ذلك صراحة، بدلاً من أن يُكتشف
      في الزيارة.
    </div>
    <div class="foot">أُعدّت من سجلات FileGuard، ولا تُصدر حكماً على المعايير.</div>
    {mark_html}
  </div>
</section>"""


def _contents(data, standards):
    rows = []
    for number, section in enumerate(standards, start=3):
        rows.append(
            f"<tr><td class='id'>{escape(section['standard'])}</td>"
            f"<td>{escape(_t(section['standard'], TITLES))}</td>"
            f"<td>{escape(section.get('ref') or '—')}</td>"
            f"<td class='pg num'>{number}</td></tr>"
        )
    tests_page = 3 + len(standards)
    closing_page = tests_page + 1
    return f"""
<section class="page toc">
  <h2>المحتويات</h2>
  <p class="lead">صفحة لكل معيار، ثم صفحة لملخص الاختبارات، ثم صفحة ختامية بما لا تُظهره الحزمة.
  الترقيم في العمود الأخير هو رقم الصفحة المطبوعة أسفلها.</p>
  <table>
    <thead><tr><th>المعيار</th><th>الموضوع</th><th>مرجع السياسة</th><th class="n">صفحة</th></tr></thead>
    <tbody>{''.join(rows)}
      <tr><td class="id">—</td><td>ملخص الاختبارات المنفذة</td><td>—</td><td class="pg num">{tests_page}</td></tr>
      <tr><td class="id">—</td><td>ما تُظهره الحزمة وما لا تُظهره</td><td>—</td><td class="pg num">{closing_page}</td></tr>
    </tbody>
  </table>
</section>"""


def _strip(metrics):
    cells = "".join(
        f"<div class='cell'><div class='v num'>{_num(value)}</div>"
        f"<div class='k'>{escape(_t(label, LABELS))}</div></div>"
        for label, value in metrics
    )
    return f"<div class='strip'>{cells}</div>"


def _tiles(metrics):
    tiles = "".join(
        f"<div class='tile'><div class='k'>{escape(_t(label, LABELS))}</div>"
        f"<div class='v'>{_num(value)}</div></div>"
        for label, value in metrics
    )
    return f"<div class='tiles'>{tiles}</div>"


def _table(table, bars=False):
    title, headings, rows = table
    head = "".join(
        f"<th class='{'n' if _is_number_only(heading) else ''}'>{escape(_t(heading, HEADINGS))}</th>"
        for heading in headings
    )
    if not rows:
        return (
            f"<p class='tbl-title'>{escape(_table_title(title))}</p>"
            f"<div class='empty'>لا توجد سجلات في هذه الفترة.</div>"
        )
    peak = 0
    if bars:
        numbers = [int(str(row[1]).replace(",", "")) for row in rows if len(row) > 1 and _is_number(row[1])]
        peak = max(numbers) if numbers else 0
    body = []
    for row in rows:
        cells = []
        for index, cell in enumerate(row):
            text = escape(_value(cell))
            if _is_number(cell):
                cell_html = f"<span class='num'>{text}</span>"
                if bars and index == 1 and peak:
                    width = max(4, int(100 * int(str(cell).replace(',', '')) / peak))
                    cell_html += f"<div class='bar'><span style='width:{width}%'></span></div>"
                cells.append(f"<td class='n'>{cell_html}</td>")
            else:
                cells.append(f"<td>{text}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (
        f"<p class='tbl-title'>{escape(_table_title(title))}</p>"
        f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"
    )


def _is_number_only(heading):
    return heading.strip().upper() in {"EVENTS", "FILES", "SESSIONS"}


def _cards(table):
    title, headings, rows = table
    if not rows:
        return (
            f"<p class='tbl-title'>{escape(_table_title(title))}</p>"
            f"<div class='empty'>لا توجد سجلات في هذه الفترة.</div>"
        )
    cards = []
    for row in rows:
        when = escape(str(row[0])) if len(row) > 0 else ""
        what = escape(_value(row[1])) if len(row) > 1 else ""
        meta = "".join(
            f"<span>{escape(_t(headings[index], HEADINGS))}: {escape(_value(value))}</span>"
            for index, value in enumerate(row[2:], start=2)
        )
        cards.append(
            f"<div class='card'><div class='top'><span class='num'>{when}</span></div>"
            f"<div class='what'>{what}</div><div class='meta'>{meta}</div></div>"
        )
    return (
        f"<p class='tbl-title'>{escape(_table_title(title))}</p>"
        f"<div class='cards'>{''.join(cards)}</div>"
    )


def _standard(section, number, total):
    standard = section["standard"]
    variant = VARIANTS.get(standard, "record")
    if variant == "activity":
        metrics = _strip(section["metrics"])
        table = _table(section["table"], bars=True)
    elif variant == "record":
        metrics = _tiles(section["metrics"])
        table = _table(section["table"])
    elif variant == "incident":
        metrics = _strip(section["metrics"])
        table = _cards(section["table"])
    else:
        metrics = _tiles(section["metrics"])
        table = _table(section["table"])
    narrative = NARRATIVE.get(standard, "")
    ref = section.get("ref") or "لم يُدخل مرجع سياسة لهذا المعيار"
    return f"""
<section class="page std {variant}">
  <div class="head">
    <span class="chip">{escape(standard)}</span>
    <h2>{escape(_t(standard, TITLES))}</h2>
    <div class="ref">مرجع السياسة الداخلية: {escape(ref)} · الصفحة {number} من {total}</div>
  </div>
  <div class="ask">
    <div class="label">نص المعيار كما ورد في دليل GAHAR (بالإنجليزية)</div>
    <p class="ltr">{escape(section['asks'])}</p>
  </div>
  <p class="narrative">{escape(narrative)}</p>
  {metrics}
  {table}
  <p class="src-label">مصدر الأرقام</p>
  <p class="src">{escape(section['source'])}</p>
</section>"""


def _tests_page(data, number, total):
    kinds = data["tests"]["kinds"]
    runs = data["tests"].get("runs") or []
    rows = []
    for kind in kinds:
        runs_count = kind.get("runs") or 0
        passed = kind.get("passed") or 0
        last = kind.get("last") or "—"
        if runs_count and passed == runs_count:
            pill = "<span class='pill ok'>ناجح</span>"
        elif runs_count:
            pill = f"<span class='pill bad'>{passed} من {runs_count}</span>"
        else:
            pill = "<span class='pill'>لم يُنفَّذ</span>"
        rows.append(
            f"<div class='row'><div class='name'>{escape(_t(kind['name'], TEST_TITLES))} {pill}</div>"
            f"<div class='what'>{escape(_t(kind['name'], TEST_WHAT) or kind.get('what', ''))}</div>"
            f"<div class='counts'>عدد المرات: <span class='num'>{runs_count}</span> · "
            f"الناجحة: <span class='num'>{passed}</span> · آخر مرة: <span class='num'>{escape(str(last))}</span></div>"
            f"</div>"
        )
    run_rows = [
        [
            _value(run.get("when", "")),
            _value(run.get("who", "")),
            _value(run.get("what", "")),
            _value(run.get("scope", "")),
            _value(run.get("result", "")),
        ]
        for run in runs
    ]
    table = (
        _table(("TESTS RUN IN THIS PERIOD", ("WHEN (UTC)", "RUN BY", "WHAT RAN", "SCOPE", "RESULT"), run_rows))
        if run_rows
        else ""
    )
    return f"""
<section class="page">
  <div class="head">
    <span class="chip">الاختبارات</span>
    <h2>ملخص الاختبارات المنفذة</h2>
    <div class="ref">كل اختبار يجري على ملفات طعم أو على نسخة، لا على ملف مريض · الصفحة {number} من {total}</div>
  </div>
  <p class="narrative">الاختبار الذي لم يُنفَّذ يظهر هنا كاختبار لم يُنفَّذ. الحزمة لا تحتسب اختباراً
  ناجحاً إلا إذا كان قد جرى فعلاً في الفترة، ولكل اختبار سطر في السجل.</p>
  <div class="check">{''.join(rows)}</div>
  {table}
</section>"""


def _closing(data, number, total):
    policy = data.get("policy_set") or {}
    covered = policy.get("covered") or []
    elsewhere = policy.get("elsewhere") or []
    covered_html = "".join(f"<span>{escape(code)}</span>" for code in covered) or "<span>—</span>"
    elsewhere_html = "".join(f"<span>{escape(code)}</span>" for code in elsewhere) or "<span>—</span>"
    return f"""
<section class="page closing">
  <div class="head">
    <span class="chip">ختام</span>
    <h2>ما تُظهره الحزمة وما لا تُظهره</h2>
    <div class="ref">الصفحة {number} من {total}</div>
  </div>
  <h3>ما تُظهره</h3>
  <p>سجل ما جرى على خوادم ملفات المستشفى في الفترة: من وصل إلى أي ملف، وما نُسخ، وما استُعيد، وما حُذف
  بموافقة، وما نبّه إليه النظام، وما نُفّذ من اختبارات. كل رقم في هذه الحزمة يعود إلى سجل داخل النظام
  يمكن فتحه ومراجعته.</p>
  <h3>سياسات المعلومات التي تغطيها هذه الحزمة</h3>
  <div class="codes">{covered_html}</div>
  <h3>سياسات لا تغطيها هذه الحزمة</h3>
  <p>هذه السياسات من مجموعة سياسات المعلومات بالمستشفى ولا يقع دليلها في FileGuard؛ تُستكمل من إداراتها
  مباشرة، وتُذكر هنا حتى لا تُفقد في الزيارة:</p>
  <div class="codes">{elsewhere_html}</div>
  <h3>ما لا تُظهره</h3>
  <p>لا تُظهر الحزمة سلامة إعداد الخوادم نفسها، ولا صلاحيات الحسابات خارج ما سُجّل من وصول إلى الملفات،
  ولا النسخ الاحتياطي على مستوى النظام الذي تنفذه جهة أخرى. ولا تقول إن أي معيار قد تحقق: الحكم لديّة
  المراجع.</p>
  <h3>إقرار</h3>
  <p>أُعدّت هذه الحزمة من سجلات النظام للفترة المذكورة على الغلاف، بلا تعديل في الأرقام.</p>
  <div class="sign">
    <div>مدير الجودة<br>الاسم والتوقيع والتاريخ</div>
    <div>مسؤول أمن المعلومات<br>الاسم والتوقيع والتاريخ</div>
  </div>
</section>"""


def html(data):
    """The whole pack as one HTML document, ready to print."""
    standards = data["sections"]
    total = len(standards) + 3
    pages = [_cover(data, standards), _contents(data, standards)]
    for index, section in enumerate(standards, start=3):
        pages.append(_standard(section, index, total))
    pages.append(_tests_page(data, len(standards) + 3, total))
    pages.append(_closing(data, total, total))
    return f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>حزمة أدلة GAHAR — {escape(data['hospital'])} — {escape(data['since'][:10])}</title>
<style>{CSS}</style></head>
<body>{''.join(pages)}</body></html>"""


def build(data):
    """Return the pack as PDF bytes.

    WeasyPrint is what shapes the Arabic and embeds the fonts. It is installed in the console image
    (see Dockerfile) and needs Pango and the Noto Arabic faces; a native Windows console without the
    GTK runtime cannot print the pack, so the error says that instead of failing with an ImportError.
    """
    try:
        from weasyprint import HTML
    except (ImportError, OSError) as exc:  # pragma: no cover - depends on the machine
        raise RuntimeError(
            "Printing the GAHAR pack needs WeasyPrint with Pango and the Noto Arabic fonts. "
            "The Docker console image has both; a native Windows console needs the GTK runtime. "
            f"({exc})"
        ) from exc

    return HTML(string=html(data), base_url=HERE).write_pdf()
