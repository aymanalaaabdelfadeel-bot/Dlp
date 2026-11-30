"""The pack as a document: Arabic first, a layout per kind of evidence, and no claim of compliance."""

import pytest
from app import gahar, gahar_doc


@pytest.fixture(autouse=True)
def context(app):
    with app.app_context():
        yield


def test_the_document_is_arabic_first_and_keeps_the_standard_wording_in_english(app):
    from tests.test_gahar import seed

    seed()
    page = gahar_doc.html(gahar.evidence())
    assert 'dir="rtl"' in page and 'lang="ar"' in page
    # Every standard has an Arabic heading and its own English wording, set left to right.
    for standard in ('IMT.05', 'IMT.06', 'IMT.12', 'QPI.10'):
        assert gahar_doc.TITLES[standard] in page
    assert 'class="ltr"' in page
    assert 'Patient records are protected from loss, destruction' in page


def test_each_kind_of_evidence_gets_its_own_layout(app):
    from tests.test_gahar import seed

    seed()
    page = gahar_doc.html(gahar.evidence())
    assert page.count('class="page std activity"') == 3  # IMT.05, IMT.08, QPI.08
    assert page.count('class="page std record"') == 4
    assert page.count('class="page std incident"') == 2
    assert 'class="check"' in page  # the tests page is a checklist


def test_it_never_says_a_standard_is_met(app):
    from tests.test_gahar import seed

    seed()
    page = gahar_doc.html(gahar.evidence())
    assert 'لا تقول هذه الحزمة إن أي معيار قد تحقق' in page
    assert 'الحكم لديّة المراجع' in page


def test_the_pack_has_one_page_per_standard_plus_three(app):
    from tests.test_gahar import seed

    seed()
    data = gahar.evidence()
    page = gahar_doc.html(data)
    assert page.count('class="page ') == len(data['sections']) + 3
