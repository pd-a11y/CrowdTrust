"""«stateless» Scoring (figure 4.4): the Trust Index composed from the blend and the fact-check,
the crowd's numbers, the reasons and the crowd as a viewer sees them (FR-VT-5), each rounded as B.9
says (rounding.py). No state, no store, no clock: plain data in and out.
"""

import math
from fractions import Fraction

from ..adapters.store import VoteRecord
from ..pipeline.interfaces import FACTORS, ReasonItem
from ..rounding import as_written, fraction_half_up, half_up, half_up_places
from .identity import Identity


def band(score: int) -> str:
    return "fake" if score < 30 else "uncertain" if score < 70 else "real"


# B.9: when reasons' fractional parts are equal, the missing points are served in a fixed order,
# the order of FACTORS: the source, then the website, then the content.
TIE_ORDER = {factor: rank for rank, factor in enumerate(FACTORS)}


def verdict_applies(fact_check: dict | None) -> bool:
    """Whether a post's fact-check snapshot holds a verdict that applies: a fact-check about this
    claim whose rating is in the rating table (FR-FC-3). Its mapped score is then the Trust Index,
    voting closes and the reputations are settled."""
    fc = fact_check or {}
    return bool(fc.get("applies")) and fc.get("mapped_score") is not None


def thousandths(weight: float) -> int:
    """A vote's weight as the store keeps it, in whole thousandths, half up (4.1.5, B.9): 0.2 is
    200 and 0.5025 is 503. Integers add up to the same total in any order, where floats may not
    (0.1 + 0.2 + 0.3). The decimal is multiplied, not the float: 1000 * 0.5025 is
    502.49999999999994."""
    return math.floor(1000 * as_written(weight) + Fraction(1, 2))


def machine_points(m: int, items: list[ReasonItem]) -> list[dict]:
    """The machine's reasons in whole points that add up to `m` minus 50, `m` being M rounded
    (B.9): each effect is rounded down, and the points still missing go one each to the items with
    the largest fractional parts, equal ones in TIE_ORDER (the largest remainder method).

    ValueError when the effects are too far from m − 50 to share it, which items that add up to
    M − 50 before rounding, as MachineScorer's do, never are.
    """
    effects = [float(item.effect) for item in items]
    points = [math.floor(effect) for effect in effects]
    missing = m - 50 - sum(points)
    if not 0 <= missing <= len(items):
        raise ValueError(f"reasons adding up to {sum(effects):g} cannot share {m - 50}")
    largest_first = sorted(
        range(len(items)),
        key=lambda i: (points[i] - effects[i], TIE_ORDER.get(items[i].factor, len(TIE_ORDER)), i),
    )
    for i in largest_first[:missing]:
        points[i] += 1
    return [
        {"factor": item.factor, "effect": point, "label": item.label}
        for item, point in zip(items, points, strict=True)
    ]


def crowd_label(real_share: float, n: int) -> str:
    if n == 0:
        return "No votes yet."
    if real_share >= 60:
        return "Most weighted votes say Real."
    if real_share <= 40:
        return "Most weighted votes say Fake."
    return "Weighted votes are split."


class Scoring:
    """The system's three scoring rules as pure functions (4.1.5), so a unit test can walk every
    branch without a store: `compose` decides the Trust Index, `reasons` what moved it from 50,
    and `crowd_view` how much of the crowd a viewer sees."""

    @staticmethod
    def compose(fact_check: dict | None, blend: dict) -> dict:
        """The score of a post: the blended index, rounded half up once and kept within 0 to 100
        (B.9), unless a fact-check applies, whose mapped score is then the Trust Index (FR-FC-3).
        Each of the two has its band (B.1).
        """
        blended = max(0, min(100, half_up(blend["trust_index"])))
        applies = verdict_applies(fact_check)
        trust = fact_check["mapped_score"] if applies else blended
        return {
            "trust_index": trust,
            "band": band(trust),
            "basis": "fact_check" if applies else "blended",
            "blended_index": blended,
            "blended_band": band(blended),
        }

    @staticmethod
    def crowd(
        blend: dict,
        m: int,
        blended: int,
        real_votes: int,
        fake_votes: int,
        real_weight: int,
        fake_weight: int,
    ) -> dict:
        """The crowd's numbers kept on the post; `effect` is the crowd's item, the difference of
        the blended index and M, each rounded (B.9).

        `real_weight` and `fake_weight` are the post's totals in whole thousandths (4.1.5). The
        Real share and n_eff come from those integers, so they are rounded exactly; the blend's
        floats of the two can lie just under an exact half. The weight holds a logarithm, so the
        blend's float is rounded, as the decimal it is written as. The level, its reason and the
        label come from the blend's numbers before they are rounded.
        """
        n_votes = real_votes + fake_votes
        total = real_weight + fake_weight
        real_share = Fraction(100 * real_weight, total) if total else Fraction(50)
        return {
            "weight_level": blend["weight_level"],
            "low_weight_reason": "no_votes" if n_votes == 0 else blend["low_weight_reason"],
            "weight": half_up_places(blend["weight"], 4),
            "real_share": fraction_half_up(real_share, 1),
            "n_eff": fraction_half_up(Fraction(total, 1000), 2),
            "real_votes": real_votes,
            "fake_votes": fake_votes,
            "effect": blended - m,
            "label": crowd_label(blend["real_share"], n_votes),
        }

    @staticmethod
    def reasons(items: list[dict], crowd: dict, shown: bool) -> dict:
        """The reasons from the baseline of 50: the machine's items, and the crowd's once the
        crowd's numbers are shown (FR-VT-5)."""
        items = list(items)
        if shown:
            items.append({"factor": "crowd", "effect": crowd["effect"], "label": crowd["label"]})
        return {"baseline": 50, "items": items}

    @staticmethod
    def crowd_view(
        crowd: dict,
        closed: bool,
        own: VoteRecord | None,
        viewer: Identity | None,
        reopens_on: str | None = None,
    ) -> dict:
        """The crowd as `viewer` sees it, two facts kept apart: its numbers are hidden until the
        viewer has voted or a verdict is published (`closed`, FR-VT-5), and the viewer may vote
        unless something stands in the way. The reason is the first that holds, in the contract's
        order. The post's state comes first and is the same for every viewer, signed in or not:
        a verdict is published, or a correction pauses voting until the Malaysian day `reopens_on`
        (4.2.5). Then the viewer's own. A paused post shows its numbers as any open post does."""
        shown = own is not None or closed
        if closed:
            reason = "verdict_published"
        elif reopens_on is not None:
            reason = "voting_paused"
        elif viewer is None:
            reason = "signed_out"
        elif own is not None:
            reason = "already_voted"
        elif not viewer.email_verified:
            reason = "email_not_verified"
        else:
            reason = None
        return {
            "weight_level": crowd["weight_level"],
            "low_weight_reason": crowd["low_weight_reason"],
            **{
                key: crowd[key] if shown else None
                for key in ("weight", "real_share", "n_eff", "real_votes", "fake_votes")
            },
            "user_vote": own.choice if own else None,
            "can_vote": reason is None,
            "cannot_vote_reason": reason,
            # The day is given with the pause and with nothing else: a verdict published during
            # the pause closes voting for good.
            "voting_reopens_on": reopens_on if reason == "voting_paused" else None,
        }
