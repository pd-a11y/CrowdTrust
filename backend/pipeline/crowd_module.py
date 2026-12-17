"""CrowdModule: the Crowd interface (figure 4.4) over the repository's crowd/ package, which the
Crowd and Reputation Lead owns. No state; each method calls one function of crowd/ with the
arguments the service has always passed it."""

from crowd.blend import blend
from crowd.reputation import judge_votes, reputation, update_author, verdict_from_score


class CrowdModule:
    def blend(self, m: float, votes: list[tuple[float, str]], k: int) -> dict:
        return blend(machine_score=m, votes=votes, k=k)

    def reputation(self, r: int, s: int) -> float:
        return reputation(r, s)

    # The new-account rule (FR-VT-3, C.2) is the crowd module's: the Crowd and Reputation Lead
    # decides who is new and the cap's effect. crowd/ has no function for it yet, so the rule
    # stands here, over crowd.reputation.reputation, until crowd/ has it.

    def is_new(self, r: int, s: int) -> bool:
        """New while no fact-check has settled one of the account's votes: r = s = 0, however
        long ago it registered (C.2)."""
        return r == 0 and s == 0

    def vote_weight(self, r: int, s: int, cap: float) -> float:
        """The account's reputation, at most cap x (r + 1): the limit is `cap` for a new account
        and rises by `cap` with each right vote; a wrong vote does not raise it (FR-VT-3)."""
        return min(self.reputation(r, s), cap * (r + 1))

    def verdict(self, mapped_score: int | None) -> str | None:
        return verdict_from_score(mapped_score)

    def settle(
        self, votes: list[tuple[str, str, str]], verdict: str, published: str
    ) -> tuple[list[str], list[str]]:
        return judge_votes(votes, verdict, published)

    def author_after(self, true_count: int, false_count: int, verdict: str) -> tuple[int, int]:
        return update_author(true_count, false_count, verdict)
