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

    def verdict(self, mapped_score: int | None) -> str | None:
        return verdict_from_score(mapped_score)

    def settle(
        self, votes: list[tuple[str, str, str]], verdict: str, published: str
    ) -> tuple[list[str], list[str]]:
        return judge_votes(votes, verdict, published)

    def author_after(self, true_count: int, false_count: int, verdict: str) -> tuple[int, int]:
        return update_author(true_count, false_count, verdict)
