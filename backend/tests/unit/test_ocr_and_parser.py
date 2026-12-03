from app.vision.document_parser import parse_document


def test_parse_document_extracts_known_fields():
    text = (
        "Student Name: Jane Doe\n"
        "Roll Number: 24CS999\n"
        "College: XYZ Institute\n"
        "Branch: Electronics\n"
        "Year: 2"
    )
    result = parse_document(text, confidence=0.9)
    assert result["fields"]["name"] == "Jane Doe"
    assert result["fields"]["roll_number"] == "24CS999"
    assert result["fields"]["college"] == "XYZ Institute"
    assert result["confidence"] == 0.9


def test_parse_document_handles_missing_fields_gracefully():
    result = parse_document("no relevant fields here", confidence=0.1)
    assert result["fields"] == {}
