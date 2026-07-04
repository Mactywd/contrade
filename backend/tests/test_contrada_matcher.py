from pathlib import Path

import pytest

from app.matching.contrada_matcher import ContradaMatcher

_CSV_HEADER = (
    "Nome Corretto della Via/Piazza/Vicolo,Tipologia,Civici / Lato,Contrada,"
    "Terzo,\"Note (confini, ambiguità, prossimità mura)\"\n"
)


def _write_csv(tmp_path: Path, rows: list[str]) -> Path:
    csv_path = tmp_path / "vie_contrade.csv"
    csv_path.write_text(_CSV_HEADER + "\n".join(rows) + "\n", encoding="utf-8")
    return csv_path


def test_ambiguous_civic_rule_returns_all_contested_contrade(tmp_path):
    # Two rows for the same street, both with an unparsable civic/side rule
    # ("lato sx salendo") — neither the loop's civic-matching nor the
    # single-candidate shortcut can resolve which one applies.
    csv_path = _write_csv(tmp_path, [
        "Via Confusa,Via,lato sx salendo,Drago,Terzo di Camollia,",
        "Via Confusa,Via,lato sx salendo,Bruco,Terzo di Camollia,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = matcher.match_extracted("Via Confusa", 4)

    assert result.contrada is None
    assert result.confidence == "uncertain"
    assert sorted(result.candidates) == ["Bruco", "Drago"]


def test_single_candidate_with_unparsable_rule_returns_that_one_contrada(tmp_path):
    csv_path = _write_csv(tmp_path, [
        "Via Incerta,Via,lato sx salendo,Selva,Terzo di Città,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = matcher.match_extracted("Via Incerta", 7)

    assert result.contrada is None
    assert result.confidence == "uncertain"
    assert result.candidates == ["Selva"]


def test_certain_match_has_no_candidates(tmp_path):
    csv_path = _write_csv(tmp_path, [
        "Via Sicura,Via,tutti,Onda,Terzo di Città,",
    ])
    matcher = ContradaMatcher(csv_path)

    result = matcher.match_extracted("Via Sicura", 1)

    assert result.contrada == "Onda"
    assert result.confidence == "certain"
    assert result.candidates == []
