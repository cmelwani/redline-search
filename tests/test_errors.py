from app.errors import AmbiguousMatchError, DocumentNotFoundError, VersionConflictError


def test_error_shape_without_details():
    err = DocumentNotFoundError("Document 'abc' not found")
    assert err.to_dict() == {
        "error": "Document 'abc' not found",
        "code": 404,
        "errorCode": "DOCUMENT_NOT_FOUND",
    }


def test_error_shape_with_details():
    err = VersionConflictError("Document has changed", details={"currentVersion": 3})
    body = err.to_dict()
    assert body["code"] == 409
    assert body["errorCode"] == "VERSION_CONFLICT"
    assert body["details"] == {"currentVersion": 3}


def test_ambiguous_match_is_422():
    assert AmbiguousMatchError("x").status_code == 422
