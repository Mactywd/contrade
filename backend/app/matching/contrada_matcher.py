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
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import pandas as pd
from unidecode import unidecode

_ABBR_MAP = {
    # "no civic number" placeholders — must be stripped before the "s." ->
    # "san " expansion below, otherwise "s.n.c." mangles into "sannc.".
    r"\bs\.n\.c\.?\b": "",
    r"\bn\.?n\.?\b": "",
    r"\bno\s+number\b": "",
    r"\bsenza\s+numero\b": "",
    r"\bv\.le\b": "viale",
    r"\bp\.za\b": "piazza",
    r"\bp\.zza\b": "piazza",
    r"\bc\.so\b": "corso",
    r"\blgo\b": "largo",
    r"\bstr\.": "strada",
    r"\bvic\.": "vicolo",
    r"\bbgo\b": "borgo",
    # "S." is almost always "San" for Siena street/square names (San Domenico,
    # San Martino, San Pietro, ...) — no "Santa"-named streets observed in the CSV.
    r"\bs\.\s*": "san ",
    r"\bpiazza\s+d\s+": "piazza di ",
    r"^il campo\b": "piazza del campo",
    # Spacing/spelling variants of the CSV's concatenated official names.
    r"\bfonte\s+nuova\b": "fontenuova",
    r"\bfonte\s+nova\b": "fontenova",
    r"\bval\s+di\s+montone\b": "valdimontone",
    r"\bvittorio emanuele secondo\b": "vittorio emanuele ii",
}

_STREET_TYPES = (
    "viale", "via", "piazza", "vicolo", "costa", "costarella", "chiasso",
    "strada", "corso", "largo", "borgo", "piazzetta", "porta",
)

_MAX_REALISTIC_CIVIC = 999


@dataclass(frozen=True)
class MatchResult:
    contrada: str | None
    confidence: str  # certain | probable | uncertain | none
    terzo: str | None = None
    candidates: list[str] = field(default_factory=list)


def _normalize(text: str) -> str:
    text = unidecode(text.lower().strip())
    for pattern, replacement in _ABBR_MAP.items():
        text = re.sub(pattern, replacement, text)
    # Any leftover periods are abbreviation punctuation whose pattern didn't
    # fully consume them (e.g. "s.n.c." only partially matches the "s.n.c"
    # strip due to \b not applying after a trailing dot) — drop them rather
    # than let them stick to the last word and break exact-string matching.
    text = text.replace(".", " ")
    text = re.sub(r"\s+", " ", text).strip()
    return text


_ARTICLE_RE = re.compile(
    r"^(viale|piazzetta|piazza|vicolo|costarella|costa|chiasso|strada|corso|"
    r"largo|borgo|porta|via|prato|pian)\s+"
    r"(?:di |del |dei |della |dello |degli |delle |dell')?(.*)$"
)


def _drop_article(normalized_street: str) -> str:
    """Collapses "via di pantaneto" and "via pantaneto" to the same key, since
    real addresses often drop the article that's part of a street's official name."""
    m = _ARTICLE_RE.match(normalized_street)
    if not m:
        return normalized_street
    return f"{m.group(1)} {m.group(2)}".strip()


_TYPE_RE = re.compile(
    r"^(viale|piazzetta|piazza|vicolo|costarella|costa|chiasso|strada|corso|"
    r"largo|borgo|via|prato|pian)\s+"
)
# Deliberately excludes "porta": "Porta X" (a city gate) is a distinct place
# from "Via/Strada X" — stripping "porta" here would make e.g. "Strada dei
# Tufi" (a Confine/border street) collide on the bare name "tufi" with the
# unrelated "Porta Tufi" (a gate, its own definite contrada), producing a
# false-confident match instead of the genuinely ambiguous Confine result.


def _drop_type(street: str) -> str:
    """Strips a leading street-type word, e.g. "via banchi di sopra" -> "banchi
    di sopra", since some listings omit the type word entirely."""
    return _TYPE_RE.sub("", street)


def _extract_street_and_civic(address: str) -> tuple[str | None, int | None, str | None]:
    """
    Returns (street_name_normalized, civic_number, civic_letter).
    Handles formats like:
      "Via di Salicotto, 12, Siena SI"
      "Piazza del Campo, Siena"
      "Via Roma 15A"

    Only the leading comma-segment (the real street) plus, if present, an
    immediately-following purely-numeric segment (the civic number) are ever
    searched. idealista addresses append a district/zone label after the
    street (e.g. "Fuori Porta Camollia", "Duprè - Piazza del Mercato") which
    frequently reuses real Sienese place names — searching the full string
    let those zone labels get matched as if they were the listing's actual
    street, producing false high-confidence contrada assignments.
    """
    addr = _normalize(address)

    segments = [s.strip() for s in addr.split(",") if s.strip()]
    head = segments[0] if segments else addr.strip()
    search_region = head
    if len(segments) > 1 and re.match(r"^\d", segments[1]):
        search_region = f"{head}, {segments[1]}"

    pattern = (
        r"^((?:viale|via|piazza|vicolo|costa|costarella|chiasso|strada|corso|"
        r"largo|borgo|piazzetta|porta)\s+[^,\d]+?)"
        r"[,\s]+(\d+)([a-z])?"
        r"(?:[,\s]|$)"
    )
    m = re.match(pattern, search_region)
    if m:
        street = m.group(1).strip().rstrip(",").strip()
        civic = int(m.group(2))
        letter = m.group(3)
        if civic > _MAX_REALISTIC_CIVIC:
            # Not a real civic number — e.g. idealista substitutes Siena's
            # postal code (53100) here when the exact address is hidden.
            civic, letter = None, None
        return street, civic, letter

    # No civic number found — try to extract just the street name
    pattern_no_civic = (
        r"^((?:viale|via|piazza|vicolo|costa|costarella|chiasso|strada|corso|"
        r"largo|borgo|piazzetta|porta)\s+.+)"
    )
    m2 = re.match(pattern_no_civic, head)
    if m2:
        street = m2.group(1).strip().rstrip(",").strip()
        return street, None, None

    # No street-type word at all (some listings give e.g. "Banchi di Sopra, 16"
    # or just "Camollia" instead of "Via Banchi di Sopra, 16") — fall back to
    # treating the text before the civic number, or the whole street segment,
    # as a bare street name and let the matcher compare it type-agnostically.
    m3 = re.match(r"^([^,\d]+?)[,\s]+(\d+)([a-z])?(?:[,\s]|$)", search_region)
    if m3:
        street = m3.group(1).strip().rstrip(",").strip()
        if street:
            civic = int(m3.group(2))
            letter = m3.group(3)
            if civic > _MAX_REALISTIC_CIVIC:
                civic, letter = None, None
            return street, civic, letter

    if head and re.match(r"^[a-z][a-z' .]*$", head):
        return head, None, None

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
    if "confine" in rule or "più contrade" in rule:
        return "border", None, None
    if "fuori le mura" in rule or "extra moenia" in rule:
        return "extra_moenia", None, None

    range_parity_match = re.search(r"(\d+)\s*[–\-]\s*(\d+)\s+(pari|dispari)", rule)
    if range_parity_match:
        low = int(range_parity_match.group(1))
        high = int(range_parity_match.group(2))
        rule_type = "range_" + range_parity_match.group(3)
        return rule_type, low, high

    if "pari" in rule and "dispari" not in rule:
        return "pari", None, None
    if "dispari" in rule:
        return "dispari", None, None

    range_match = re.search(r"(\d+)\s*[–\-]\s*(\w+)", rule)
    if range_match:
        low = int(range_match.group(1))
        high_str = range_match.group(2)
        if high_str.isdigit():
            high = int(high_str)
            # NOTE: a bare range is treated as a literal continuous span here
            # (e.g. "3-5" means 3, 4 and 5). Whether it should instead be
            # parity-restricted is decided later in ContradaMatcher.match(),
            # where sibling rows for the same street are visible — that's
            # the only place we can tell a literal contiguous range (e.g.
            # Piazzetta Luigi Bonelli's disjoint "1-2" / "3-5") apart from a
            # same-parity-bounded half of a street split between two
            # contrade (e.g. Via Casato di Sotto's overlapping "2-88" / "1-59").
            return "range", low, high
        else:
            return "range", low, 9999

    single_match = re.search(r"^(\d+)$", rule.strip())
    if single_match:
        n = int(single_match.group(1))
        return "range", n, n

    return "other", None, None


def _is_extra_moenia(contrada: str) -> bool:
    contrada = contrada.lower()
    return "fuori le mura" in contrada or "extra moenia" in contrada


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
    if rule_type == "range_pari":
        return civic % 2 == 0 and rmin <= civic <= rmax
    if rule_type == "range_dispari":
        return civic % 2 != 0 and rmin <= civic <= rmax
    return False


class ContradaMatcher:
    def __init__(self, csv_path: Path | str):
        df = pd.read_csv(csv_path, dtype=str).fillna("")
        df.columns = ["name", "tipo", "civici", "contrada", "terzo", "note"]
        df["name_normalized"] = df["name"].apply(_normalize)
        df["name_no_article"] = df["name_normalized"].apply(_drop_article)
        df["name_bare"] = df["name_no_article"].apply(_drop_type)
        self._df = df

    def match(self, address: str) -> MatchResult:
        street, civic, _ = _extract_street_and_civic(address)
        if street is None:
            return MatchResult(contrada=None, confidence="none")
        return self.match_extracted(street, civic)

    def match_extracted(self, street_name: str | None, civic_number: int | None) -> MatchResult:
        """
        Same candidate-lookup + civic-rule logic as match(), but takes an
        already-extracted street name and civic number directly (e.g. from
        an LLM-based extractor) instead of re-parsing a raw address string.
        street_name goes through the same _normalize() the regex path
        applies before comparing against the CSV's name_normalized column.
        """
        if not street_name:
            return MatchResult(contrada=None, confidence="none")
        street = _normalize(street_name)
        civic = civic_number

        candidates = self._df[self._df["name_normalized"] == street]
        if candidates.empty:
            # Addresses often drop an article that's part of the street's official
            # name (e.g. "Via Pantaneto" for "Via di Pantaneto") — compare with it removed.
            candidates = self._df[self._df["name_no_article"] == _drop_article(street)]
        if candidates.empty:
            # Some listings omit the street-type word entirely (e.g. "Banchi di
            # Sopra" instead of "Via Banchi di Sopra") — compare type-agnostically.
            # name_bare has both the type word AND the article stripped (it's
            # derived from name_no_article), so the query must go through the
            # same two-step reduction or e.g. "Strada dei Tufi" (article kept)
            # never matches CSV's "tufi" (article dropped before type-drop).
            candidates = self._df[self._df["name_bare"] == _drop_type(_drop_article(street))]
        if candidates.empty:
            # Some listings give only a surname (e.g. "Via Duprè", "Via
            # Pianigiani", "Via Minzoni") for a street officially named with a
            # full given name ("Via Giovanni Duprè", "Via Giuseppe
            # Pianigiani", "Viale Don Giovanni Minzoni") — match on the CSV
            # name's last word, but only when it's unambiguous.
            bare = _drop_type(street)
            if " " not in bare:
                last_word_matches = self._df[
                    self._df["name_bare"].str.split().str[-1] == bare
                ]
                if len(last_word_matches) == 1:
                    candidates = last_word_matches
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
        parsed_rows = [
            (row, *_parse_civic_rule(row["civici"]))
            for _, row in candidates.iterrows()
            if "Confine" not in row["contrada"]
        ]

        # Bare (non-pari/dispari) ranges are literal continuous spans by
        # default (see _parse_civic_rule). But when two such ranges for
        # candidate rows actually overlap numerically, they can only coexist
        # if each is implicitly restricted to the parity of its own bounds
        # (e.g. Via Casato di Sotto: "2-88" Aquila and "1-59" Onda overlap,
        # so they must mean even-only / odd-only respectively). Ranges that
        # don't overlap (e.g. Piazzetta Luigi Bonelli: "1-2" then "3-5") stay
        # literal continuous spans.
        range_indices = [i for i, p in enumerate(parsed_rows) if p[1] == "range"]
        for i in range_indices:
            _, _, rmin_i, rmax_i = parsed_rows[i]
            for j in range_indices:
                if j == i:
                    continue
                _, _, rmin_j, rmax_j = parsed_rows[j]
                if rmin_i <= rmax_j and rmin_j <= rmax_i:  # overlap
                    if rmin_i % 2 == rmax_i % 2:
                        row_i = parsed_rows[i][0]
                        new_type = "range_pari" if rmin_i % 2 == 0 else "range_dispari"
                        parsed_rows[i] = (row_i, new_type, rmin_i, rmax_i)
                    break

        for row, rule_type, rmin, rmax in parsed_rows:
            if rule_type == "border":
                continue
            if rule_type == "extra_moenia":
                # Outside the historic city walls — not actually part of any
                # of the 17 contrade's territory, so there's no real contrada
                # to assign rather than an uncertain guess.
                return MatchResult(contrada=None, confidence="none", terzo=row["terzo"])

            if _civic_matches_rule(civic, rule_type, rmin, rmax):
                if _is_extra_moenia(row["contrada"]):
                    # Outside the historic city walls — same reasoning as the
                    # rule_type == "extra_moenia" branch above: not actually
                    # part of any of the 17 contrade's territory.
                    return MatchResult(contrada=None, confidence="none", terzo=row["terzo"])
                return MatchResult(
                    contrada=row["contrada"],
                    confidence="certain",
                    terzo=row["terzo"],
                )

        # If only one non-border candidate and no civic, it's the only
        # possible contrada for that street, so it's certain.
        non_border = candidates[~candidates["contrada"].str.contains("Confine", case=False, na=False)]
        if len(non_border) == 1:
            row = non_border.iloc[0]
            rule_type, _, _ = _parse_civic_rule(row["civici"])
            if rule_type == "other":
                # Civic/side rule couldn't be parsed (e.g. "lato sx salendo") — the
                # street is genuinely split between contrade and we can't tell which
                # side this address is on, so don't guess, but the one contrada we
                # do know about is worth surfacing as a contested candidate.
                return MatchResult(
                    contrada=None,
                    confidence="uncertain",
                    terzo=row["terzo"],
                    candidates=[row["contrada"]],
                )
            return MatchResult(contrada=row["contrada"], confidence="certain", terzo=row["terzo"])

        contested = sorted(non_border["contrada"].unique().tolist())
        return MatchResult(contrada=None, confidence="uncertain", candidates=contested)


@lru_cache(maxsize=1)
def get_matcher() -> ContradaMatcher:
    csv_path = Path("/app/data/vie_contrade.csv")
    if not csv_path.exists():
        # Fallback for local dev
        csv_path = Path(__file__).parent.parent.parent.parent / "data" / "vie_contrade.csv"
    return ContradaMatcher(csv_path)
