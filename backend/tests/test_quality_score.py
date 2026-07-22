import pytest

from app.scraping.quality_score import compute_quality_score


def _score(**overrides):
    base = dict(
        contrada_confidence="none",
        images_count=0,
        description=None,
        size=None,
        rooms=None,
        bathrooms=None,
        floor=None,
        price_per_sqm=None,
        median_price_per_sqm=None,
    )
    base.update(overrides)
    return compute_quality_score(**base)


def test_full_certain_listing_scores_100():
    score = _score(
        contrada_confidence="certain",
        images_count=8,
        description="x" * 200,
        size=80,
        rooms=3,
        bathrooms=1,
        floor=2,
        price_per_sqm=2000,
        median_price_per_sqm=3000,  # r < 0.8 → 35 punti pieni
    )
    assert score == pytest.approx(100.0)


def test_bare_none_listing_scores_neutral_price_only():
    # Tutto vuoto: 0 confidenza + 0 completezza + 17 (prezzo neutro) = 17
    assert _score() == pytest.approx(17.0)


@pytest.mark.parametrize(
    ("confidence", "points"),
    [("certain", 25.0), ("probable", 18.0), ("uncertain", 10.0), ("none", 0.0)],
)
def test_confidence_points(confidence, points):
    # Isola la componente confidenza: prezzo neutro (17) come offset noto
    assert _score(contrada_confidence=confidence) == pytest.approx(points + 17.0)


def test_images_capped_at_8():
    assert _score(images_count=20) == _score(images_count=8)
    assert _score(images_count=4) == pytest.approx(_score() + 9.0)  # 4/8 × 18


def test_description_needs_200_chars():
    assert _score(description="x" * 199) == _score()
    assert _score(description="x" * 200) == pytest.approx(_score() + 10.0)


def test_ground_floor_counts_as_filled():
    # floor=0 (piano terra) è un valore valido, non "mancante"
    assert _score(floor=0) == pytest.approx(_score() + 3.0)


@pytest.mark.parametrize(
    ("ratio", "points"),
    [(0.5, 35.0), (0.8, 35.0), (0.9, 26.0), (1.0, 17.0), (1.15, 8.5), (1.3, 0.0), (2.0, 0.0)],
)
def test_price_interpolation(ratio, points):
    score = _score(price_per_sqm=int(ratio * 1000), median_price_per_sqm=1000.0)
    assert score == pytest.approx(points, abs=0.01)


def test_missing_price_or_median_is_neutral():
    assert _score(price_per_sqm=None, median_price_per_sqm=1000.0) == pytest.approx(17.0)
    assert _score(price_per_sqm=2000, median_price_per_sqm=None) == pytest.approx(17.0)
