"""4.3.6 of the system design, the differential test of the crowd path: one sequence of votes goes
to the offline crowd simulator and to the API, and after every vote the two give the same Trust
Index, the same weight for each vote and the same reputation (4.1.5; objective O2).

Each voter has a past record (votes a fact-check judged right and wrong), an account age and a
choice. The record and the age are written to the store before the votes, as the tests of votes
seed an account; the votes then go through POST /posts/{id}/vote in order, on one Malaysian day,
with no verdict, so the post stays open.

Where each side's numbers come from:

- The service: `Votes.vote` (backend/service/vote.py) takes the reputation and the weight from
  `CrowdModule` (backend/pipeline/crowd_module.py) and keeps both on the vote in whole
  thousandths (4.1.5); `Posts.apply_score` blends M with the two totals; `Scoring.compose` and
  `Scoring.crowd` round the result as the contract gives it (B.9). The test reads the answer of
  GET /posts/{id} and the votes the store keeps.
- The simulator gives the Trust Index: `crowd.simulator.full_index` on the votes so far, with k
  and the new-account cap taken from the service's settings. Each `Vote` carries the voter's
  reputation as the service keeps it: `crowd.reputation.reputation` of the drawn record, to whole
  thousandths by the rule of 4.1.5, computed here from the record.
- The crowd's three published numbers (its weight, the share of Real votes, n_eff) are compared
  with exact values computed here with fractions from the same whole thousandths: n_eff is the sum
  of the weights, the volume factor that sum over itself plus k, the Real share the Real weights
  over the sum. The agreement, one minus the squared entropy of that share, holds a logarithm and
  is the one step computed in floats, through `crowd.blend.entropy`.

Compared exactly after every vote: the Trust Index (the simulator's, rounded as the contract
rounds it), its band, the numbers of Real and Fake votes, each kept vote's reputation and weight
against the simulator's for that vote, and the crowd's weight (4 places), Real share (1 place) and
n_eff (2 places), each the exact value rounded half up (B.9). One value of the weight is the
exception, ONE_SIDED_TIE: with every vote on one side the agreement is 1 and the weight is n_eff
over n_eff plus k, and the only one of those at an exact half that forty votes can reach is
0.21875, at an n_eff of 11.2 with k = 40. The crowd module's float of it is 0.21874999999999997,
which the service can only round to 0.2187, where the rule gives 0.2188; both are accepted there,
and nowhere else.

What the comparison cannot see. The Trust Index is rounded on both sides from the blend's float,
which at a few exact halves lies just under its half (M = 70 and 4.8 weighted Fake votes:
62.49999999999999, published as 62).

What the simulator is fed. The service keeps every weight in whole thousandths and blends those
(4.1.5), so this test hands the simulator each reputation in whole thousandths too. The simulator
itself does not round: its own experiments (4.3.4) run it on exact reputations, and so run, it can
differ from the service by one point of the Trust Index. The smallest case found: one voter, not
new, with 3 votes judged right and 24 wrong, votes Fake on a post whose machine score is
91.81563812936642, with k = 40. The service blends a weight of 0.138 and gives 91; the simulator
blends 4/29 and gives 92.

A new account is one with no settled vote, r = s = 0, however long ago it registered (FR-VT-3,
C.2). The simulator's `Vote.is_new` is set by that rule, and the account's age is drawn apart
from it, so that a service that capped by age would differ.

A voter who votes again with the other choice is refused with already_voted (one vote per account
and post, FR-VT-2): the service keeps the first vote, so the simulator's list keeps it too, and
the two still agree.

The file runs on the memory store whatever store the suite is given: it compares numbers, the
store is not what it tests, and a hundred sequences of up to forty votes are slow on the emulator.
"""

import math
from dataclasses import dataclass
from datetime import timedelta
from fractions import Fraction

from hypothesis import given, settings
from hypothesis import strategies as st

from backend.adapters.memory_store import MemoryStore
from backend.pipeline.interfaces import MachineResult, ReasonItem, text_hash
from backend.times import iso
from crowd.blend import entropy
from crowd.reputation import reputation
from crowd.simulator import Settings as SimulatorSettings
from crowd.simulator import Vote, band, full_index

from .conftest import agree, auth
from .test_robustness import STEADY, Clock, FakeMachine, ManyUsers, make

# One voter at most per account, and no more than forty on a post (the size of a drawn sequence).
MOST_VOTERS = 40
MOST_RECORD = 40  # each of r and s, as in the simulator's longest history

# The places the contract publishes each of the crowd's numbers to (B.9).
PLACES = {"weight": 4, "real_share": 1, "n_eff": 2}
# The one weight at an exact half that forty votes on one side can reach, n_eff 11.2 and k = 40.
ONE_SIDED_TIE = Fraction(21875, 100000)

property_settings = settings(max_examples=100, deadline=None, derandomize=True)


@dataclass(frozen=True)
class Voter:
    """One account and its vote: its record (r right, s wrong), whether it registered a day ago
    or long ago, and its choice."""

    right: int
    wrong: int
    young: bool
    choice: str


class MachineAt(FakeMachine):
    """The machine module, answering a given M for every post, with one reason that adds up to
    M minus 50 (4.1.5)."""

    def __init__(self, m: float):
        super().__init__()
        self.m = m

    def score(self, post, author):
        return MachineResult(
            m=self.m,
            c=self.m,
            s=None,
            website_rating=None,
            author=author,
            items=[ReasonItem("content", self.m - 50, "Reads like news.")],
            text_sha256=text_hash(post.text),
        )


# ------------------------------------------------------------------ the voter's record


def is_new(voter: Voter) -> bool:
    """New while no vote of the account has settled, however old the account (C.2)."""
    return voter.right == 0 and voter.wrong == 0


def half_up(value) -> int:
    """`value` to the nearest whole number, an exact half going up (B.9). The test's own rule,
    on the exact value: the service's rounding is one of the things compared."""
    return math.floor(Fraction(value) + Fraction(1, 2))


def kept_reputation(voter: Voter) -> int:
    """The voter's reputation in whole thousandths, an exact half going up (4.1.5, B.9). The
    reputation is the simulator's own, `crowd.reputation.reputation` of the record; it is taken
    to thousandths from the exact fraction, since the float can lie just under an exact half
    (39/80)."""
    exact = Fraction(voter.right + 1, voter.right + voter.wrong + 2)
    assert reputation(voter.right, voter.wrong) == float(exact)
    return half_up(1000 * exact)


# ------------------------------------------------------------------ the service's side


def token_of(n: int) -> str:
    return f"tok-user-{n}"


def open_post(m: float):
    """A service on the test clock and the memory store, and one checked post with machine score
    `m` and no verdict. Returns the client, the clock and the post's id."""
    clock, store = Clock(), MemoryStore()
    client, _ = make(STEADY, store=store, verifier=ManyUsers(), machine=MachineAt(m), clock=clock)
    post_id = client.post(
        "/checks", json={"url": "https://x.com/sample_city_news/status/1845000000000000000"}
    ).json()["post_id"]
    return client, clock, post_id


def seed_voter(client, clock, n: int, voter: Voter) -> None:
    """Account n agrees to the privacy notice, then gets the voter's record and creation time."""
    agree(client, [token_of(n)])
    store = client.app.state.service.store
    user = store.get_user(f"user{n}")
    user.r, user.s = voter.right, voter.wrong
    age = timedelta(days=1) if voter.young else timedelta(days=400)
    user.created_at = iso(clock() - age)
    store.put_user(user)


def cast(client, post_id: str, n: int, choice: str):
    return client.post(f"/posts/{post_id}/vote", json={"vote": choice}, headers=auth(token_of(n)))


def as_answered(client, post_id: str, n: int) -> dict:
    """The post as voter n reads it back through the API."""
    body = client.get(f"/posts/{post_id}", headers=auth(token_of(n))).json()
    return {
        **body["crowd"],
        "trust_index": body["score"]["trust_index"],
        "band": body["score"]["band"],
    }


# ------------------------------------------------------------------ the simulator's side


def simulator_settings(client) -> SimulatorSettings:
    """The simulator's k and new-account cap, taken from the service's settings."""
    service = client.app.state.service.settings
    return SimulatorSettings(k=service.crowd_k, new_account_cap=service.new_account_cap)


def simulator_vote(voter: Voter) -> Vote:
    """The voter as the simulator sees it, its reputation as the service keeps it."""
    return Vote(voter.choice, kept_reputation(voter) / 1000, is_new(voter))


def simulator_weight(vote: Vote, sim: SimulatorSettings) -> float:
    """The weight `full_index` gives a vote: its reputation, at most the cap for a new account."""
    if vote.is_new:
        return min(vote.reputation, sim.new_account_cap)
    return vote.reputation


def simulator_trust(m: float, votes: list[Vote], sim: SimulatorSettings) -> int:
    """The simulator's Trust Index, rounded half up and kept in 0 to 100 as the contract gives
    it (B.9)."""
    return max(0, min(100, half_up(full_index(m, votes, sim))))


# ------------------------------------------------------------------ the crowd's exact numbers


def exact_crowd(weights: list[tuple[int, str]], k: int) -> dict:
    """The crowd's weight, Real share and n_eff from the votes' weights in whole thousandths."""
    n_eff = Fraction(sum(w for w, _ in weights), 1000)
    real = Fraction(sum(w for w, choice in weights if choice == "real"), 1000)
    share = real / n_eff if n_eff else Fraction(1, 2)
    volume = n_eff / (n_eff + k)
    agreement = Fraction(1 - entropy(float(share)) ** 2)
    return {"weight": volume * agreement, "real_share": 100 * share, "n_eff": n_eff}


def assert_crowd_published(answered: dict, exact: dict) -> None:
    """Each published number is the exact value at its places, an exact half going up (B.9)."""
    for key, places in PLACES.items():
        expected = [half_up(exact[key] * 10**places) / 10**places]
        if key == "weight" and exact[key] == ONE_SIDED_TIE:
            expected = [0.2187, 0.2188]
        assert answered[key] in expected, (key, answered, exact)


# ------------------------------------------------------------------ the comparison


def assert_vote_kept(client, post_id: str, n: int, vote: Vote, sim: SimulatorSettings) -> None:
    """The vote the store keeps carries the reputation and the weight the simulator gives it."""
    kept = client.app.state.service.store.get_vote(post_id, f"user{n}")
    assert kept.reputation_at_cast == round(1000 * vote.reputation), (n, kept)
    assert kept.weight == round(1000 * simulator_weight(vote, sim)), (n, kept)


def assert_trust_agrees(
    answered: dict, m: float, votes: list[Vote], sim: SimulatorSettings
) -> None:
    """The post's Trust Index and band against the simulator's after `votes`."""
    trust = simulator_trust(m, votes, sim)
    assert answered["trust_index"] == trust, (answered, votes)
    assert answered["band"] == band(trust)


def assert_agree(answered: dict, m: float, votes: list[Vote], sim: SimulatorSettings) -> None:
    """The post's answer, as a voter reads it, against the simulator after `votes`."""
    assert_trust_agrees(answered, m, votes, sim)
    real_votes = sum(1 for v in votes if v.choice == "real")
    assert (answered["real_votes"], answered["fake_votes"]) == (real_votes, len(votes) - real_votes)
    weights = [(round(1000 * simulator_weight(v, sim)), v.choice) for v in votes]
    assert_crowd_published(answered, exact_crowd(weights, sim.k))


def run_sequence(m: float, voters: list[Voter], again: int | None = None) -> dict:
    """Sends `voters` to both sides one vote at a time and compares them after every vote; then,
    if `again` is given, that voter votes again with the other choice and the two still agree.
    Returns the post's last answer."""
    client, clock, post_id = open_post(m)
    sim = simulator_settings(client)
    for n, voter in enumerate(voters):
        seed_voter(client, clock, n, voter)
    votes: list[Vote] = []
    # Before any vote: the crowd's numbers reach only a voter (FR-VT-5), so the Trust Index alone.
    answered = as_answered(client, post_id, 0)
    assert_trust_agrees(answered, m, votes, sim)
    for n, voter in enumerate(voters):
        response = cast(client, post_id, n, voter.choice)
        assert response.status_code == 200, response.text
        vote = simulator_vote(voter)
        votes.append(vote)
        assert_vote_kept(client, post_id, n, vote, sim)
        answered = as_answered(client, post_id, n)
        assert_agree(answered, m, votes, sim)
    if again is not None:
        other = "fake" if voters[again].choice == "real" else "real"
        response = cast(client, post_id, again, other)
        assert response.status_code == 409 and response.json()["code"] == "already_voted"
        assert_vote_kept(client, post_id, again, votes[again], sim)
        answered = as_answered(client, post_id, again)
        assert_agree(answered, m, votes, sim)
    return answered


# ------------------------------------------------------------------ the drawn sequences


@st.composite
def voters_drawn(draw):
    """A voter: new (no record) or with a record of 1 to 80 judged votes; registered a day or
    a long time ago, apart from whether it is new; and a choice."""
    if draw(st.booleans()):
        right, wrong = 0, 0
    else:
        right = draw(st.integers(0, MOST_RECORD))
        wrong = draw(st.integers(1 if right == 0 else 0, MOST_RECORD))
    return Voter(right, wrong, draw(st.booleans()), draw(st.sampled_from(["real", "fake"])))


@property_settings
@given(
    m=st.floats(0, 100, allow_nan=False),
    voters=st.lists(voters_drawn(), max_size=MOST_VOTERS),
    data=st.data(),
)
def test_the_simulator_and_the_service_agree_after_every_vote(m, voters, data):
    again = None
    if voters:
        again = data.draw(st.none() | st.integers(0, len(voters) - 1), label="votes again")
    run_sequence(m, voters, again)


# ------------------------------------------------------------------ the fixed cases


def test_with_no_vote_the_trust_index_is_the_machine_score():
    answered = run_sequence(62.4, [])
    assert answered["trust_index"] == 62


def test_a_machine_score_at_an_exact_half_goes_up():
    """B.9: 62.5 is 63 and 61.5 is 62; rounding to the even neighbour would give 62 for both."""
    assert run_sequence(62.5, [])["trust_index"] == 63
    assert run_sequence(61.5, [])["trust_index"] == 62


def test_only_new_accounts_each_weigh_the_cap():
    voters = [Voter(0, 0, young, "fake") for young in (True, False, True, False, True)]
    answered = run_sequence(55.0, voters)
    assert answered["n_eff"] == 1.0  # five votes of 0.2 each


def test_only_accounts_with_a_perfect_record():
    voters = [Voter(MOST_RECORD, 0, False, "real") for _ in range(8)]
    answered = run_sequence(40.0, voters)
    assert answered["real_share"] == 100


def test_a_tie_of_weights_leaves_the_machine_score():
    """Equal weights on both sides: the share of Real votes is 50, the agreement 0, so the crowd
    weighs nothing and the Trust Index is M again."""
    voters = [Voter(3, 1, False, "real"), Voter(3, 1, True, "fake")]
    answered = run_sequence(73.0, voters)
    assert (answered["trust_index"], answered["weight"], answered["real_share"]) == (73, 0, 50)


def test_the_crowds_numbers_at_an_exact_half_go_up():
    """B.9: an n_eff of 1.035 is 1.04 and a Real share of 56.25 is 56.3, where rounding the float,
    or an exact half to the even neighbour, gives 1.03 and 56.2."""
    # 0.5 and 107/200, 0.535
    answered = run_sequence(50.0, [Voter(1, 1, False, "real"), Voter(106, 92, False, "real")])
    assert answered["n_eff"] == 1.04
    # 0.9 for Real and 0.7 for Fake: 9/16
    answered = run_sequence(50.0, [Voter(8, 0, False, "real"), Voter(6, 2, False, "fake")])
    assert answered["real_share"] == 56.3


def test_a_reputation_at_an_exact_half_thousandth_is_kept_rounded_up():
    """201/400 is 0.5025, kept as 503 thousandths: `assert_vote_kept` compares it exactly."""
    run_sequence(50.0, [Voter(200, 198, False, "real")])


def test_the_one_sided_tie_of_the_weight():
    """Fourteen votes of 0.8 on one side: n_eff 11.2, the weight at an exact half."""
    answered = run_sequence(50.0, [Voter(3, 0, False, "real") for _ in range(14)])
    assert answered["n_eff"] == 11.2 and answered["weight"] in (0.2187, 0.2188)


def test_a_voter_who_votes_again_with_the_other_choice_changes_nothing():
    voters = [Voter(5, 2, False, "real"), Voter(0, 0, True, "fake"), Voter(1, 0, True, "real")]
    answered = run_sequence(48.0, voters, again=0)
    assert (answered["real_votes"], answered["fake_votes"]) == (2, 1)
