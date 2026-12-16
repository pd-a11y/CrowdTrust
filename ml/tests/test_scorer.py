"""Contract tests for the QTrust runtime scorer using a tiny invented release."""

import json

import pytest
import tensorflow as tf
from tensorflow.keras.preprocessing.text import Tokenizer

from backend.tests.machine_contract import check_machine_scorer
from ml.quantum import QuantumLayer
from ml.scorer import QTrustScorer


def _write_tiny_release(folder):
    folder.mkdir()
    sequence_length, vocabulary_size, embedding_dimension = 150, 5000, 100
    tokenizer = Tokenizer(num_words=vocabulary_size)
    tokenizer.fit_on_texts(
        [
            "from next month all city buses will be free on weekends",
            "evidence reports claim prices rose today",
            "truth false real fake news",
        ]
    )
    (folder / "tokenizer.json").write_text(tokenizer.to_json(), encoding="utf-8")

    inputs = tf.keras.layers.Input(shape=(sequence_length,))
    x = tf.keras.layers.Embedding(vocabulary_size, embedding_dimension)(inputs)
    x = tf.keras.layers.Conv1D(256, 5, activation="linear")(x)
    x = tf.keras.layers.GlobalMaxPooling1D()(x)
    x = tf.keras.layers.Dense(4, activation="linear", name="cnn_features")(x)
    x = QuantumLayer(name="quantum_layer_output")(x)
    outputs = tf.keras.layers.Dense(1, activation="sigmoid", name="class_pred")(x)
    model = tf.keras.Model(inputs, outputs)
    tf.keras.utils.set_random_seed(17)
    model.save_weights(str(folder / "quantum_4i4o.weights.h5"))

    # Use a score produced by this release as its reference C0, matching release B.10.
    from tensorflow.keras.preprocessing.sequence import pad_sequences

    encoded = pad_sequences(
        tokenizer.texts_to_sequences(["from next month all city buses will be free on weekends"]),
        maxlen=sequence_length,
    )
    raw = float(model.predict(encoded, verbose=0)[0, 0])
    c0 = 100.0 * raw
    config = {
        "variant": "hybrid",
        "seed": 17,
        "best_epoch": 1,
        "best_validation_loss": 0.7,
        "sequence_length": sequence_length,
        "vocabulary_size": vocabulary_size,
        "embedding_dimension": embedding_dimension,
        "calibration": {"method": "temperature_scaling", "temperature": 1.0},
        "combining": {
            "source_weight": 0.4,
            "content_weight": 0.6,
            "source_prior_strength": 2.0,
        },
        "reference_content_score": c0,
        "label_rule": "Test-only fixture.",
    }
    (folder / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return c0


def test_scorer_keeps_machine_contract(tmp_path):
    folder = tmp_path / "tiny-release"
    c0 = _write_tiny_release(folder)
    scorer = QTrustScorer(folder, model_version="test-0", reference_content_score=c0)
    assert check_machine_scorer(scorer, "test-0") == []


def test_scorer_fails_fast_for_a_missing_release_file(tmp_path):
    folder = tmp_path / "empty-release"
    folder.mkdir()
    with pytest.raises(FileNotFoundError, match="config.json"):
        QTrustScorer(folder, model_version="test-0", reference_content_score=50.0)


def test_scorer_rejects_manifest_reference_mismatch(tmp_path):
    folder = tmp_path / "tiny-release"
    c0 = _write_tiny_release(folder)
    with pytest.raises(ValueError, match="does not match"):
        QTrustScorer(folder, model_version="test-0", reference_content_score=c0 + 1.0)


def test_source_score_shrinks_sparse_reputation_toward_neutral_prior(tmp_path):
    folder = tmp_path / "tiny-release"
    c0 = _write_tiny_release(folder)
    scorer = QTrustScorer(folder, model_version="test-0", reference_content_score=c0)

    from backend.pipeline.interfaces import AuthorRecord

    new_author = AuthorRecord("new", 0.5, 0, 0)
    one_correct = AuthorRecord("one-correct", 2 / 3, 1, 0)
    established = AuthorRecord("established", 21 / 22, 20, 0)
    assert scorer._source_score(new_author) == pytest.approx(50.0)
    assert scorer._source_score(one_correct) == pytest.approx(55.5555556)
    assert scorer._source_score(one_correct) < 100 * one_correct.reputation
    assert scorer._source_score(established) > scorer._source_score(one_correct)


def test_three_factor_shapley_sums_to_m_minus_50_and_zeroes_reference_website():
    import pytest

    from ml.scorer import combine_three_factors, three_factor_shapley

    # Unmatched institutional handle uses reference website rating (0.0 -> website_term = 0.0).
    m_unmatched = combine_three_factors(4.0, 0.0, -3.0)
    shap_unmatched = three_factor_shapley(4.0, 0.0, -3.0)
    assert shap_unmatched["website"] == pytest.approx(0.0)
    assert sum(shap_unmatched.values()) == pytest.approx(m_unmatched - 50.0)

    # Boundary clipping still preserves efficiency (sum == m - 50.0).
    m_clipped = combine_three_factors(40.0, 35.0, 40.0)
    shap_clipped = three_factor_shapley(40.0, 35.0, 40.0)
    assert m_clipped == pytest.approx(100.0)
    assert sum(shap_clipped.values()) == pytest.approx(m_clipped - 50.0)

def test_scorer_three_factor_lookup_and_reason_shapley_efficiency(tmp_path):
    from backend.pipeline.interfaces import AuthorRecord, ReadPost

    folder = tmp_path / "tiny-release-3f"
    c0 = _write_tiny_release(folder)
    cfg_path = folder / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["combining"]["website_weight"] = 0.15
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

    scorer = QTrustScorer(folder, model_version="test-3f", reference_content_score=c0)
    author = AuthorRecord("Reuters", 0.8, 10, 2)
    post = ReadPost(
        source="web",
        read_via="paste",
        url=None,
        author_handle=None,
        posted_at=None,
        text="evidence reports claim prices rose today",
    )
    res = scorer.score(post, author)
    assert res.website_rating is None
    assert "website" not in {item.factor for item in res.items}
    assert sum(item.effect for item in res.items) == pytest.approx(res.m - 50.0)

def test_scorer_matched_institutional_handle_emits_website_reason_and_shapley_sum(tmp_path):
    from backend.pipeline.interfaces import AuthorRecord, ReadPost
    from ml.org_ratings import OrgRatingEntry

    folder = tmp_path / "tiny-release-matched"
    c0 = _write_tiny_release(folder)
    cfg_path = folder / "config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    cfg["combining"]["website_weight"] = 0.15
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

    scorer = QTrustScorer(
        folder,
        model_version="test-3f",
        reference_content_score=c0,
        website_ratings={"reuters": OrgRatingEntry(domain="reuters.com", rating=85.0)},
    )
    author = AuthorRecord("Reuters", 0.8, 10, 2)
    setattr(author, "handle", "@Reuters")
    post = ReadPost(
        source="x",
        read_via="api",
        url="https://x.com/Reuters/status/1",
        author_handle="@Reuters",
        posted_at="2026-12-16T00:00:00Z",
        text="evidence reports claim prices rose today",
    )
    res = scorer.score(post, author)
    assert res.website_rating == pytest.approx(85.0)
    assert [item.factor for item in res.items] == ["source", "website", "content"]
    website_item = res.items[1]
    assert "reuters.com" in website_item.label
    assert "85 out of 100" in website_item.label
    assert sum(item.effect for item in res.items) == pytest.approx(res.m - 50.0)