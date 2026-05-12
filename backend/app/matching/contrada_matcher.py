"""
Assigns a Siena contrada to a raw address string using vie_contrade.csv.

The CSV has several matching rules per row:
- "tutti"           → whole street belongs to this contrada
- "pari"            → even civic numbers only
- "dispari"         → odd civic numbers only
- "N–M"             → civic numbers in range N..M (inclusive)
- "Confine (...)"   → disputed border, confidence = uncertain
- "Fuori le Mura"   → extra-moenia, use proximity note
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import pandas as pd
from unidecode import unidecode

_ABBR_MAP = {
    r"\bv\.le\b": "viale",
    r"\bp\.za\b": "piazza",
    r"\bp\.zza\b": "piazza",
    r"\bc\.so\b": "corso",
    r"\blgo\b": "largo",
    r"\bstr\.\b": "strada",
    r"\bvic\.\b": "vicolo",
    r"\bbgo\b": "borgo",
}

_STREET_TYPES = (
    "viale", "via", "piazza", "vicolo", "costa", "costarella", "chiasso",
    "strada", "corso", "largo", "borgo", "piazzetta", "porta",
)


@dataclass(frozen=True)
class MatchResult:
    contrada: str | None
    confidence: str  # certain | probable | uncertain | none
    terzo: str | None = None


def _normalize(text: str) -> str:
    text = unidecode(text.lower().strip())
    for pattern, replacement in _ABBR_MAP.items():
        text = re.sub(pattern, replacement, text)
    text = re.sub(r"\s+", " ", text)
    return text


def _extract_street_and_civic(address: str) -> tuple[str | None, int | None, str | None]:
    """
    Returns (street_name_normalized, civic_number, civic_letter).
    Handles formats like:
      "Via di Salicotto, 12, Siena SI"
      "Piazza del Campo, Siena"
      "Via Roma 15A"
    """
    addr = _normalize(address)

    pattern = (
        r"((?:viale|via|piazza|vicolo|costa|costarella|chiasso|strada|corso|"
        r"largo|borgo|piazzetta|porta)\s+[^,\d]+?)"
        r"[,\s]+(\d+)([a-z])?"
        r"(?:[,\s]|$)"
    )
    m = re.search(pattern, addr)
    if m:
        street = m.group(1).strip().rstrip(",").strip()
        civic = int(m.group(2))
        letter = m.group(3)
        return street, civic, letter

    # No civic number found — try to extract just the street name
    pattern_no_civic = (
        r"((?:viale|via|piazza|vicolo|costa|costarella|chiasso|strada|corso|"
        r"largo|borgo|piazzetta|porta)\s+[^,]+)"
    )
    m2 = re.search(pattern_no_civic, addr)
    if m2:
        street = m2.group(1).strip().rstrip(",").strip()
        return street, None, None

    return None, None, None


def _parse_civic_rule(rule: str) -> tuple[str, int | None, int | None]:
    """
    Parses the "Civici / Lato" field from the CSV.
    Returns (rule_type, range_min, range_max) where rule_type is one of:
      "tutti", "pari", "dispari", "range", "border", "extra_moenia", "other"
    """
    rule = rule.strip().lower()
    if not rule or rule == "—" or rule == "-":
        return "tutti", None, None
    if "tutti" in rule:
        return "tutti", None, None
    if "pari" in rule and "dispari" not in rule:
        return "pari", None, None
    if "dispari" in rule:
        return "dispari", None, None
    if "confine" in rule or "più contrade" in rule:
        return "border", None, None
    if "fuori le mura" in rule or "extra moenia" in rule:
        return "extra_moenia", None, None

    range_match = re.search(r"(\d+)\s*[–\-]\s*(\w+)", rule)
    if range_match:
        low = int(range_match.group(1))
        high_str = range_match.group(2)
        if high_str.isdigit():
            return "range", low, int(high_str)
        else:
            return "range", low, 9999

    single_match = re.search(r"^(\d+)$", rule.strip())
    if single_match:
        n = int(single_match.group(1))
        return "range", n, n

    return "other", None, None


def _civic_matches_rule(civic: int | None, rule_type: str, rmin: int | None, rmax: int | None) -> bool:
    if rule_type == "tutti":
        return True
    if civic is None:
        return rule_type == "tutti"
    if rule_type == "pari":
        return civic % 2 == 0
    if rule_type == "dispari":
        return civic % 2 != 0
    if rule_type == "range":
        return rmin <= civic <= rmax
    return False


class ContradaMatcher:
    def __init__(self, csv_path: Path | str):
        df = pd.read_csv(csv_path, dtype=str).fillna("")
        df.columns = ["name", "tipo", "civici", "contrada", "terzo", "note"]
        df["name_normalized"] = df["name"].apply(_normalize)
        self._df = df

    def match(self, address: str) -> MatchResult:
        street, civic, _ = _extract_street_and_civic(address)
        if street is None:
            return MatchResult(contrada=None, confidence="none")

        candidates = self._df[self._df["name_normalized"] == street]
        if candidates.empty:
            # Fuzzy fallback: check if the normalized street is contained
            candidates = self._df[self._df["name_normalized"].str.contains(
                re.escape(street), regex=True, na=False
            )]
            if candidates.empty:
                return MatchResult(contrada=None, confidence="none")

        # Check for border rows first
        border_rows = candidates[candidates["contrada"].str.contains("Confine", case=False, na=False)]
        if not border_rows.empty and len(candidates) == len(border_rows):
            terzo = border_rows.iloc[0]["terzo"] if not border_rows.empty else None
            return MatchResult(contrada=None, confidence="uncertain", terzo=terzo)

        # Try to find a specific match using civic number rules
        for _, row in candidates.iterrows():
            if "Confine" in row["contrada"]:
                continue

            rule_type, rmin, rmax = _parse_civic_rule(row["civici"])

            if rule_type == "border":
                continue
            if rule_type == "extra_moenia":
                # Assign by proximity note
                return MatchResult(
                    contrada=row["contrada"],
                    confidence="uncertain",
                    terzo=row["terzo"],
                )

            if _civic_matches_rule(civic, rule_type, rmin, rmax):
                confidence = "certain" if rule_type == "tutti" else "probable"
                return MatchResult(
                    contrada=row["contrada"],
                    confidence=confidence,
                    terzo=row["terzo"],
                )

        # If only one non-border candidate and no civic, return it as probable
        non_border = candidates[~candidates["contrada"].str.contains("Confine", case=False, na=False)]
        if len(non_border) == 1:
            row = non_border.iloc[0]
            return MatchResult(contrada=row["contrada"], confidence="probable", terzo=row["terzo"])

        return MatchResult(contrada=None, confidence="uncertain")


@lru_cache(maxsize=1)
def get_matcher() -> ContradaMatcher:
    csv_path = Path("/app/data/vie_contrade.csv")
    if not csv_path.exists():
        # Fallback for local dev
        csv_path = Path(__file__).parent.parent.parent.parent / "data" / "vie_contrade.csv"
    return ContradaMatcher(csv_path)
