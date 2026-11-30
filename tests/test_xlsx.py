"""The .xlsx writer the weekly report attaches: a file Excel and LibreOffice both open."""

import io
import zipfile

from app import xlsx


def sheets_of(content):
    """{sheet path: xml text} for one workbook, so a test can read what a person would see."""
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {
            name: archive.read(name).decode('utf-8')
            for name in archive.namelist()
            if name.startswith('xl/worksheets/')
        }


def test_column_letters_go_past_z(app):
    assert xlsx.column(0) == 'A'
    assert xlsx.column(25) == 'Z'
    assert xlsx.column(26) == 'AA'
    assert xlsx.column(701) == 'ZZ'
    assert xlsx.column(702) == 'AAA'


def test_a_sheet_name_obeys_excels_rules(app):
    assert xlsx.sheet_name('Share usage') == 'Share usage'
    assert xlsx.sheet_name('a/b:c*d?e[f]g\\h') == 'a b c d e f g h'
    assert len(xlsx.sheet_name('x' * 60)) == 31
    assert xlsx.sheet_name('') == 'Sheet'


def test_a_workbook_has_one_sheet_part_per_sheet(app):
    content = xlsx.build([('Summary', [['Files protected', 3]]), ('People', [['Name'], ['ahmed']])])
    parts = sheets_of(content)
    assert sorted(parts) == ['xl/worksheets/sheet1.xml', 'xl/worksheets/sheet2.xml']
    assert 'Files protected' in parts['xl/worksheets/sheet1.xml']
    assert 'ahmed' in parts['xl/worksheets/sheet2.xml']
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        workbook = archive.read('xl/workbook.xml').decode()
        assert 'name="Summary"' in workbook and 'name="People"' in workbook
        assert '[Content_Types].xml' in archive.namelist()


def test_a_number_stays_a_number_and_text_is_text(app):
    content = xlsx.build([('Numbers', [['Files', 40], ['Empty', None], ['Text', '0040']])])
    sheet = sheets_of(content)['xl/worksheets/sheet1.xml']
    assert '<c r="B1"><v>40</v></c>' in sheet
    assert '<c r="B2">' not in sheet  # an empty cell is left out, not written as zero
    assert 't="inlineStr"' in sheet and '>0040<' in sheet


def test_marks_in_a_windows_path_do_not_break_the_file(app):
    content = xlsx.build([('Names', [['\\\\HOSP-FILE01\\Shares\\R&D <final>.xlsx']])])
    sheet = sheets_of(content)['xl/worksheets/sheet1.xml']
    assert 'R&amp;D &lt;final&gt;.xlsx' in sheet


def test_a_control_character_from_an_event_log_is_dropped(app):
    content = xlsx.build([('Names', [['broken\x07name.docx']])])
    sheet = sheets_of(content)['xl/worksheets/sheet1.xml']
    assert 'brokenname.docx' in sheet
