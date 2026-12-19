import os
import re
from collections import Counter
from pathlib import Path

import requests
from dotenv import load_dotenv

API_URL = "https://factchecktools.googleapis.com/v1alpha1/claims:search"
ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def get_api_key():
    """Load the Google Fact Check API key from the repository root .env."""
    load_dotenv(dotenv_path=ENV_PATH)

    api_key = os.getenv("GOOGLE_FACT_CHECK_API_KEY")

    if not api_key:
        raise ValueError(
            "GOOGLE_FACT_CHECK_API_KEY not found. "
            "Please configure it in the repository root .env file."
        )

    return api_key


def extract_numbers(text):
    return re.findall(r"\b\d+(?:\.\d+)?\b", text)


def check_numbers(post_claim, fact_check_claim):
    post_numbers = extract_numbers(post_claim)
    fact_numbers = extract_numbers(fact_check_claim)

    return post_numbers == fact_numbers


def match_claim(post_claim, fact_check_claim):
    if not post_claim or not fact_check_claim:
        return {
            "Similarity": 0,
            "Numbers Match": False,
            "Match": False
        }

    post_words = re.findall(r"\b\w+\b", post_claim.lower())
    fact_words = re.findall(r"\b\w+\b", fact_check_claim.lower())

    post_count = Counter(post_words)
    fact_count = Counter(fact_words)

    common_words = set(post_count) & set(fact_count)

    common = sum(
        min(post_count[word], fact_count[word])
        for word in common_words
    )

    total = sum(post_count.values()) + sum(fact_count.values())

    similarity = (2 * common / total) if total else 0

    numbers_match = check_numbers(post_claim, fact_check_claim)
    is_match = similarity >= 0.5 and numbers_match

    return {
        "Similarity": round(similarity, 3),
        "Numbers Match": numbers_match,
        "Match": is_match
    }


def extract_fact_check_results(data):
    results = []

    claims = data.get("claims", [])

    for claim in claims:
        claim_text = claim.get("text", "")

        for review in claim.get("claimReview", []):
            results.append({
                "Claim": claim_text,
                "Publisher": review.get("publisher", {}).get("name"),
                "Rating": review.get("textualRating"),
                "URL": review.get("url"),
                "Review Date": review.get("reviewDate")
            })

    return results


def search_fact_checks(query, page_size=10):
    """Search Google Fact Check Tools API and return structured results."""
    if not query or not query.strip():
        raise ValueError("Query cannot be empty.")

    params = {
        "query": query,
        "key": get_api_key(),
        "pageSize": page_size
    }

    response = requests.get(API_URL, params=params, timeout=30)
    response.raise_for_status()

    data = response.json()

    return extract_fact_check_results(data)


def main():
    post_claim = "COVID-19 vaccines cause male infertility."

    print("===== FACT CHECK API RESULTS =====")

    results = search_fact_checks(
        query="COVID-19 vaccines cause infertility",
        page_size=10
    )

    print("Number of results:", len(results))

    for result in results:
        print("\nFact-check Claim:", result["Claim"])
        print("Publisher:", result["Publisher"])
        print("Rating:", result["Rating"])
        print("Review Date:", result["Review Date"])
        print("URL:", result["URL"])

        matching_result = match_claim(
            post_claim,
            result["Claim"]
        )

        print("Similarity:", matching_result["Similarity"])
        print("Numbers Match:", matching_result["Numbers Match"])
        print("Match:", matching_result["Match"])
        print("--------------------")


if __name__ == "__main__":
    main()
