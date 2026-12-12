"""Index book: constituents win, otherwise implied sleeves, else empty."""

from __future__ import annotations

from tests._hookutil import load_script


def _msry():
    detail = {
        "index_id": "msry",
        "constituents": {"data": []},
        "implied_sleeves": [
            {
                "sleeve": "u3",
                "lower_rate_id": "u3-2026-12-4",
                "upper_rate_id": "u3-2026-12-4.1",
                "weight": 1.0,
            },
            {
                "sleeve": "cpi",
                "lower_rate_id": "hcpi-2026-12-3.4",
                "upper_rate_id": "hcpi-2026-12-3.5",
                "weight": 1.0,
            },
        ],
    }
    rates = {
        "u3-2026-12-4": {"sources": [{"market_id": "kalshi:KXU3-26DEC-T3.9"}]},
        "u3-2026-12-4.1": {"sources": [{"market_id": "kalshi:KXU3-26DEC-T4.0"}]},
        "hcpi-2026-12-3.4": {"sources": [{"market_id": "kalshi:KXCPIYOY-26DEC-T3.3"}]},
        "hcpi-2026-12-3.5": {"sources": [{"market_id": "kalshi:KXCPIYOY-26DEC-T3.4"}]},
    }
    return detail, rates


def test_msry_book_is_implied_sleeves_not_the_empty_constituents_array():
    module = load_script("index_book.py")
    detail, rates = _msry()
    book = module.index_book(detail, rates)
    assert book["index"] == "msry"
    assert book["book"] == "sleeves"
    assert book["book"] != "empty"
    assert [leg["market_id"] for leg in book["legs"]] == [
        "kalshi:KXU3-26DEC-T3.9",
        "kalshi:KXU3-26DEC-T4.0",
        "kalshi:KXCPIYOY-26DEC-T3.3",
        "kalshi:KXCPIYOY-26DEC-T3.4",
    ]
    assert [(leg["sleeve"], leg["role"], leg["rate_id"]) for leg in book["legs"]] == [
        ("u3", "lower", "u3-2026-12-4"),
        ("u3", "upper", "u3-2026-12-4.1"),
        ("cpi", "lower", "hcpi-2026-12-3.4"),
        ("cpi", "upper", "hcpi-2026-12-3.5"),
    ]
    assert all(leg["exchange"] == "kalshi" and leg["side"] == "yes" for leg in book["legs"])
    assert all(leg["weight"] == 1.0 for leg in book["legs"])


def test_constituent_market_id_wins_over_implied_sleeves():
    module = load_script("index_book.py")
    detail, rates = _msry()
    detail["index_id"] = "basket"
    detail["constituents"] = {
        "data": [{"market_id": "kalshi:ONE", "weight": 0.5}]
    }
    book = module.index_book(detail, rates)
    assert book["book"] == "constituents"
    assert [leg["market_id"] for leg in book["legs"]] == ["kalshi:ONE"]
    assert book["legs"][0]["role"] == "constituent"
    assert book["legs"][0]["weight"] == 0.5
    assert "kalshi:KXU3-26DEC-T3.9" not in [leg["market_id"] for leg in book["legs"]]


def test_truncated_constituent_page_is_not_the_book():
    module = load_script("index_book.py")
    detail = {
        "index_id": "houser_kalshi",
        "constituents_count": 861,
        "constituents": {
            "truncated": True,
            "meta": {"total": 285},
            "data": [{"market_id": "kalshi:KXHOUSERACE-LA06-26-R", "weight": 0.01}],
        },
    }
    book = module.index_book(detail, {})
    assert book["book"] == "incomplete"
    assert book["legs"] == []


def test_index_slug_is_not_labeled_kalshi():
    module = load_script("index_book.py")
    detail = {
        "index_id": "red",
        "constituents": {"data": [{"market_id": "presr_kalshi", "weight": 0.25}]},
    }
    book = module.index_book(detail, {})
    assert book["book"] == "constituents"
    assert book["legs"][0]["exchange"] is None
    assert book["legs"][0]["market_id"] == "presr_kalshi"


def test_neither_source_is_an_empty_book():
    module = load_script("index_book.py")
    book = module.index_book(
        {"index_id": "bare", "constituents": {"data": []}, "implied_sleeves": []},
        {},
    )
    assert book["book"] == "empty"
    assert book["legs"] == []
