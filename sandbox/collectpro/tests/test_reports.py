from collectpro.services.reports import list_reports, supported_formats


def test_only_pdf_reports_are_available():
    reports = list_reports()
    assert len(reports) == 3
    assert all(r["format"] == "pdf" for r in reports)
    assert supported_formats() == {"pdf"}


def test_report_list_is_a_copy():
    first = list_reports()
    first[0]["title"] = "changed"
    assert list_reports()[0]["title"] != "changed"
