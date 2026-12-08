import pytest
from pension_ask_us.schemas import AskResponse, DocumentTable

@pytest.mark.parametrize("mode", ["model", "extractive", "fallback", "no_evidence"])
@pytest.mark.parametrize("text", [
    "The table below shows rates.", "Refer to Table 1.", "The attached tables explain eligibility.",
    "See the rate TABLE.", "This tabular summary explains it.", "No table is available.",
])
def test_every_response_path_forbids_table_mentions_without_data(mode, text):
    response = AskResponse(question="Question", answer=text, sources=[], generation_mode=mode)
    assert "table" not in response.answer.lower()
    assert "tabular" not in response.answer.lower()
    assert response.generation_mode == "no_evidence"

@pytest.mark.parametrize("headers,rows", [
    ([], []), (["Pay", "Rate"], []), (["Pay", "Rate"], [["100"]]),
    (["Pay", "Rate"], [["100", ""]]), (["", "Rate"], [["100", "5%"]]),
])
def test_empty_or_malformed_data_does_not_count_as_a_displayed_table(headers, rows):
    response = AskResponse(question="Question", answer="See Table 1.", sources=[],
        selected_rate="5%", evidence_tables=[DocumentTable(title="Rates", headers=headers, rows=rows)])
    assert response.evidence_tables == []
    assert response.selected_rate is None
    assert "table" not in response.answer.lower()

def test_valid_table_and_ordinary_prose_are_preserved():
    table = DocumentTable(title="Rates", headers=["Pay", "Rate"], rows=[["100", "5%"]])
    response = AskResponse(question="Question", answer="See the table below.", sources=[], evidence_tables=[table])
    assert response.answer == "See the table below."
    assert response.evidence_tables == [table]
    plain = AskResponse(question="Question", answer="Eligibility depends on qualifying service.", sources=[])
    assert plain.answer == "Eligibility depends on qualifying service."
