from pathlib import Path

from app.matching.contrada_matcher import ContradaMatcher
from app.scraping.runner import _try_zone_match

_CSV_HEADER = (
    "Nome Corretto della Via/Piazza/Vicolo,Tipologia,Civici / Lato,Contrada,"
    "Terzo,\"Note (confini, ambiguità, prossimità mura)\"\n"
)


def _write_csv(tmp_path: Path, rows: list[str]) -> Path:
    csv_path = tmp_path / "vie_contrade.csv"
    csv_path.write_text(_CSV_HEADER + "\n".join(rows) + "\n", encoding="utf-8")
    return csv_path


def test_disagreeing_zone_segments_return_all_contested_contrade(tmp_path):
    csv_path = _write_csv(tmp_path, [
        "Piazza Uno,Piazza,tutti,Drago,Terzo di Camollia,",
        "Piazza Due,Piazza,tutti,Bruco,Terzo di Camollia,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = _try_zone_match("Piazza Uno - Piazza Due, Siena", matcher)

    assert result is not None
    assert result.contrada is None
    assert result.confidence == "uncertain"
    assert sorted(result.candidates) == ["Bruco", "Drago"]


def test_single_agreeing_zone_segment_has_no_candidates_list(tmp_path):
    csv_path = _write_csv(tmp_path, [
        "Piazza Uno,Piazza,tutti,Drago,Terzo di Camollia,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = _try_zone_match("Piazza Uno, Siena", matcher)

    assert result is not None
    assert result.contrada == "Drago"
    assert result.confidence == "uncertain"
    assert result.candidates == []


def test_single_segment_itself_ambiguous_surfaces_its_candidates(tmp_path):
    # A single zone-label segment (e.g. "San Francesco") whose own CSV rows
    # are contested between two contrade must surface those names — not
    # collapse to a generic "no candidates" ambiguous result.
    csv_path = _write_csv(tmp_path, [
        "Piazza Tre,Piazza,1-10,Bruco,Terzo di Camollia,",
        "Piazza Tre,Piazza,11-20,Giraffa,Terzo di Camollia,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = _try_zone_match("Piazza Tre, Siena", matcher)

    assert result is not None
    assert result.contrada is None
    assert result.confidence == "uncertain"
    assert sorted(result.candidates) == ["Bruco", "Giraffa"]
