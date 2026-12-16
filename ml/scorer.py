"""The CPU QTrust machine scorer used by the public CrowdTrust service.

The source signal uses only the author's settled fact-check record supplied by the service. The
Beta reputation is a smoothed estimate, so an author with no record has a neutral 0.5 prior. The
ERD has no independent source-credibility field or verified account metadata yet; do not infer
those values from an X handle or from the content model.
"""

from __future__ import annotations

from collections.abc import Mapping
from itertools import permutations
import json
import math
from pathlib import Path

import numpy as np

from backend.pipeline.interfaces import (
    AuthorRecord,
    MachineResult,
    ReadPost,
    ReasonItem,
    text_hash,
)
from ml.org_ratings import OrgRatingEntry, lookup_org_rating
from ml.text import clean_text


def combine_three_factors(
    source_term: float,
    website_term: float,
    content_term: float,
) -> float:
    """Combine weighted source, website, and content offsets around 50.0, clipped to 0..100."""
    return min(
        100.0,
        max(0.0, 50.0 + float(source_term) + float(website_term) + float(content_term)),
    )


def three_factor_shapley(
    source_term: float,
    website_term: float,
    content_term: float,
    *,
    include_website: bool = True,
) -> dict[str, float]:
    """Exact permutation Shapley values over linear three-factor combination, cached by subset."""
    active_terms: dict[str, float] = {
        "source": float(source_term),
        "content": float(content_term),
    }
    if include_website:
        active_terms["website"] = float(website_term)

    factor_names = (
        ("source", "website", "content") if include_website else ("source", "content")
    )
    cache: dict[tuple[str, ...], float] = {}

    def eval_subset(subset: tuple[str, ...]) -> float:
        key = tuple(sorted(subset))
        if key not in cache:
            active_set = set(key)
            cache[key] = combine_three_factors(
                active_terms["source"] if "source" in active_set else 0.0,
                active_terms["website"] if "website" in active_set else 0.0,
                active_terms["content"] if "content" in active_set else 0.0,
            )
        return cache[key]

    baseline = eval_subset(())
    n_perms = 6 if len(factor_names) == 3 else 2
    totals = {name: 0.0 for name in factor_names}

    for perm in permutations(factor_names):
        seen: list[str] = []
        prev = baseline
        for name in perm:
            seen.append(name)
            curr = eval_subset(tuple(seen))
            totals[name] += curr - prev
            prev = curr

    return {name: totals[name] / n_perms for name in factor_names}


class QTrustScorer:
    """Load one immutable release and score content plus the author's verified record."""

    def __init__(
        self,
        folder: Path,
        *,
        model_version: str,
        reference_content_score: float,
        website_ratings: Mapping[str, OrgRatingEntry] | None = None,
    ) -> None:
        self.folder = Path(folder)
        self.model_version = model_version
        self.reference_content_score = float(reference_content_score)
        self.website_ratings: dict[str, OrgRatingEntry] = dict(website_ratings or {})
        if (
            not math.isfinite(self.reference_content_score)
            or not 0 < self.reference_content_score < 100
        ):
            raise ValueError("reference_content_score must be finite and between 0 and 100")
        if not model_version or len(model_version) > 63:
            raise ValueError("model_version must be a non-empty release version")

        config_path = self.folder / "config.json"
        tokenizer_path = self.folder / "tokenizer.json"
        weights_path = self.folder / "quantum_4i4o.weights.h5"
        for path in (config_path, tokenizer_path, weights_path):
            if not path.is_file():
                raise FileNotFoundError(f"model release file is missing: {path}")

        try:
            self.config = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"cannot read {config_path.name}: {error}") from error
        if self.config.get("variant") != "hybrid":
            raise ValueError("config.json must describe the hybrid QTrust variant")
        if not math.isclose(
            float(self.config.get("reference_content_score", math.nan)),
            self.reference_content_score,
            rel_tol=0.0,
            abs_tol=1e-9,
        ):
            raise ValueError("manifest reference_content_score does not match config.json")
        self.sequence_length = int(self.config.get("sequence_length", 0))
        self.vocabulary_size = int(self.config.get("vocabulary_size", 0))
        self.embedding_dimension = int(self.config.get("embedding_dimension", 0))
        self.temperature = float(self.config.get("calibration", {}).get("temperature", math.nan))
        combining_cfg = self.config.get("combining", {})
        self.source_weight = float(combining_cfg.get("source_weight", math.nan))
        self.content_weight = float(combining_cfg.get("content_weight", math.nan))
        self.source_prior_strength = float(combining_cfg.get("source_prior_strength", math.nan))
        self.website_weight = float(combining_cfg.get("website_weight", 0.0))
        if self.sequence_length < 1 or self.vocabulary_size < 2 or self.embedding_dimension < 1:
            raise ValueError("invalid model dimensions in config.json")
        if not math.isfinite(self.temperature) or self.temperature <= 0:
            raise ValueError("calibration temperature must be finite and positive")
        if not math.isclose(self.source_weight + self.content_weight, 1.0, abs_tol=1e-12):
            raise ValueError("combining weights must add up to 1")
        if self.source_weight <= 0 or self.content_weight <= 0:
            raise ValueError("combining weights must be positive")
        if not math.isfinite(self.source_prior_strength) or self.source_prior_strength <= 0:
            raise ValueError("source_prior_strength must be finite and positive")
        if not math.isfinite(self.website_weight) or self.website_weight < 0:
            raise ValueError("website_weight must be finite and non-negative")

        # Runtime ML dependencies are imported only with this public scorer module.
        import tensorflow as tf
        from tensorflow.keras.preprocessing.sequence import pad_sequences
        from tensorflow.keras.preprocessing.text import tokenizer_from_json

        from ml.quantum import QuantumLayer

        try:
            self.tokenizer = tokenizer_from_json(tokenizer_path.read_text(encoding="utf-8"))
            self.model = self._build_model(tf, QuantumLayer)
            self.model.load_weights(str(weights_path))
        except Exception as error:
            raise ValueError(f"cannot load QTrust release in {self.folder}: {error}") from error
        self._pad_sequences = pad_sequences
        self._tf = tf

        # Compile and execute one prediction during startup, not on the first user request.
        warm = self._encode("warm up prediction")
        self._content_probability(warm)

    def _build_model(self, tf, quantum_layer):
        layers = tf.keras.layers
        inputs = layers.Input(shape=(self.sequence_length,))
        x = layers.Embedding(self.vocabulary_size, self.embedding_dimension)(inputs)
        x = layers.Conv1D(256, 5, activation="linear")(x)
        x = layers.GlobalMaxPooling1D()(x)
        x = layers.Dense(4, activation="linear", name="cnn_features")(x)
        x = quantum_layer(name="quantum_layer_output")(x)
        outputs = layers.Dense(1, activation="sigmoid", name="class_pred")(x)
        return tf.keras.Model(inputs, outputs)

    def _encode(self, text: str) -> np.ndarray:
        cleaned = clean_text(text)[:5000]
        sequences = self.tokenizer.texts_to_sequences([cleaned])
        return self._pad_sequences(sequences, maxlen=self.sequence_length)

    def _content_probability(self, encoded: np.ndarray) -> float:
        prediction = self.model(encoded, training=False)
        probability = float(np.asarray(prediction).reshape(-1)[0])
        # Temperature scaling is fitted on validation data and stored in config.json.
        probability = min(max(probability, 1e-7), 1.0 - 1e-7)
        logit = math.log(probability / (1.0 - probability)) / self.temperature
        return 1.0 / (1.0 + math.exp(-logit))

    def score(self, post: ReadPost, author: AuthorRecord | None) -> MachineResult:
        c = 100.0 * self._content_probability(self._encode(post.text))
        removed = author is not None and author.reputation is None
        s = (
            None
            if author is None or removed
            else self._source_score(author, self.source_prior_strength)
        )
        handle = getattr(author, "handle", None) if author is not None else None
        domain, website_rating = (
            (None, None)
            if author is None or removed
            else lookup_org_rating(handle, self.website_ratings)
        )
        has_website = website_rating is not None and domain is not None

        source_term = 0.0 if s is None else self.source_weight * (s - 50.0)
        website_term = (
            self.website_weight * (float(website_rating) - 50.0) if has_website else 0.0
        )
        content_term = self.content_weight * (c - self.reference_content_score)

        m = combine_three_factors(source_term, website_term, content_term)
        effects = three_factor_shapley(
            source_term,
            website_term,
            content_term,
            include_website=has_website,
        )

        items: list[ReasonItem] = []
        if author is not None:
            source_label = (
                "The author's record was removed at their request."
                if removed
                else self._source_reason(author)
            )
            items.append(ReasonItem("source", float(effects["source"]), source_label))
        if has_website:
            website_label = (
                f"The account belongs to {domain}, whose rating is "
                f"{float(website_rating):.0f} out of 100."
            )
            items.append(ReasonItem("website", float(effects["website"]), website_label))
        items.append(
            ReasonItem(
                "content",
                float(effects["content"]),
                "The words of the post moved the score.",
            )
        )
        return MachineResult(
            m=float(m),
            c=float(c),
            s=None if s is None else float(s),
            website_rating=float(website_rating) if has_website else None,
            author=author,
            items=items,
            text_sha256=text_hash(post.text),
        )

    @staticmethod
    def _source_score(author: AuthorRecord, prior_strength: float = 2.0) -> float:
        """Shrink sparse Beta reputation estimates toward 50 until more evidence arrives.

        The Beta reputation already has a neutral prior. This confidence step makes the amount of
        verified history visible in S: n/(n+k) is confidence in the observed reputation, and k is
        the strength of the neutral source prior.
        """
        if author.reputation is None:
            raise ValueError("a removed author record has no source score")
        n = author.true_count + author.false_count
        confidence = n / (n + prior_strength)
        return 50.0 + confidence * (100.0 * float(author.reputation) - 50.0)

    @staticmethod
    def _source_reason(author: AuthorRecord) -> str:
        """Explain the settled record and the neutral prior used for a cold-start author."""
        n = author.true_count + author.false_count
        if n == 0:
            return (
                "No fact-checked history is available for this author; "
                "the source signal uses a neutral prior."
            )
        return (
            "The author's Beta reputation is adjusted for the size of the fact-checked history "
            f"({author.true_count} true, {author.false_count} false; {n} total)."
        )

    def explain_words(self, text: str, before_batch=None):
        raise NotImplementedError("word-level explanations are not included in this release")
