"""Tests for edi2zotero.zotero_api: comparison helpers, the library scan and
batched writes. pyzotero is mocked."""

from __future__ import annotations

from unittest.mock import MagicMock

from edi2zotero import zotero_api as za


def test_norm_doi_strips_resolver_and_case():
    assert za.norm_doi("https://doi.org/10.6073/PASTA/ABC") == "10.6073/pasta/abc"
    assert za.norm_doi("doi: 10.6073/pasta/abc") == "10.6073/pasta/abc"


def test_item_doi_reads_extra_when_no_doi_field():
    assert za.item_doi({"extra": "Note\nDOI: 10.6073/X"}) == "10.6073/x"
    assert za.item_doi({"DOI": "10.6073/Y", "extra": "DOI: 10.6073/X"}) == "10.6073/y"


def test_creators_key_treats_two_field_and_single_field_alike():
    a = [{"creatorType": "author", "lastName": "Doe", "firstName": "John"}]
    b = [{"creatorType": "author", "name": "John  Doe"}]
    assert za.creators_key(a) == za.creators_key(b)


def test_convert_type_keeps_shared_fields_and_identity():
    old = {"key": "K", "version": 4, "itemType": "document", "title": "T", "publisher": "P", "tags": [{"tag": "x"}]}
    new = za.convert_type(old, {"itemType": "dataset", "title": "", "tags": [], "repository": ""})
    assert new == {"itemType": "dataset", "title": "T", "tags": [{"tag": "x"}], "repository": "", "key": "K", "version": 4}


def _zot(items):
    zot = MagicMock()
    zot.items.side_effect = lambda limit, start, **kw: items[start:start + limit]
    return zot


def test_scan_library_records_protected_parents_by_note_prefix():
    items = [
        {"data": {"key": "A", "itemType": "journalArticle"}},
        {"data": {"key": "B", "itemType": "dataset"}},
        {"data": {"key": "NA", "itemType": "note", "parentItem": "A", "note": "<p>Source&nbsp;DB: publication_id 7</p>"}},
        {"data": {"key": "NB", "itemType": "note", "parentItem": "B", "note": "<p>Field notes; Source DB later</p>"}},
        {"data": {"key": "AT", "itemType": "attachment", "parentItem": "A"}},
    ]
    lib = za.scan_library(_zot(items), protect_note_prefix="source db")
    assert set(lib.parents) == {"A", "B"}
    assert list(lib.protected) == ["A"]
    assert lib.protected["A"].startswith("Source DB: publication_id 7")


def test_scan_library_without_prefix_protects_nothing():
    items = [
        {"data": {"key": "A", "itemType": "journalArticle"}},
        {"data": {"key": "NA", "itemType": "note", "parentItem": "A", "note": "<p>Source DB: 1</p>"}},
    ]
    assert za.scan_library(_zot(items)).protected == {}


def test_scan_library_pages_through_everything():
    items = [{"data": {"key": f"K{i}", "itemType": "book"}} for i in range(250)]
    assert len(za.scan_library(_zot(items)).parents) == 250


def test_post_items_batches_and_reports_failures():
    zot = MagicMock()

    def create(chunk):
        return {"successful": {str(i): {"key": f"N{i}"} for i in range(len(chunk)) if i != 1},
                "failed": {"1": {"code": 412, "message": "Item has been modified"}}}

    zot.create_items.side_effect = create
    results = za.post_items(zot, [{"title": str(i)} for i in range(60)])
    assert zot.create_items.call_count == 2  # 50 + 10
    assert results[0] == (True, "N0")
    assert results[1] == (False, "412 Item has been modified")
    assert len(results) == 60
