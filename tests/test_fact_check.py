from factcheck.fact_check import match_claim


def test_identical_claims_match():
    result = match_claim(
        "COVID-19 vaccines cause male infertility.",
        "COVID-19 vaccines cause male infertility."
    )

    assert result["Similarity"] == 1.0
    assert result["Numbers Match"] is True
    assert result["Match"] is True


def test_different_numbers_do_not_match():
    result = match_claim(
        "Malaysia has 34 million people.",
        "Malaysia has 35 million people."
    )

    assert result["Numbers Match"] is False
    assert result["Match"] is False


def test_empty_claim_does_not_match():
    result = match_claim("", "Malaysia has 34 million people.")

    assert result["Similarity"] == 0
    assert result["Numbers Match"] is False
    assert result["Match"] is False


def test_unrelated_claims_do_not_match():
    result = match_claim(
        "The weather is sunny today.",
        "Malaysia has 34 million people."
    )

    assert result["Match"] is False
