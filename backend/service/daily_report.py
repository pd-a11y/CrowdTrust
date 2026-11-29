"""The daily report of suspicious votes (system design 4.1.7, the detection layer; appendix C.2;
table 4.10, the row on suspicious votes).

When the daily job closes the previous day's votes entries, it looks at every post that has a
votes entry of that day and computes four quantities from the data already in the store, never
from an IP address:

- `new_share`: the share of the day's votes cast by new accounts. New is the crowd module's rule,
  no settled vote (r = s = 0, C.2), judged on the account's record as it is now, however old the
  account is. A vote without an account (anonymised) is not new.
- `surge`: the day's votes over the post's earlier daily rate. The rate is the votes cast before
  the day over the days from the post's first check to the day before, never taken as less than
  one vote a day; a post first checked that day has no earlier rate, so its surge is its number
  of votes.
- `concentration`: the larger of the day's Real and Fake counts over their sum.
- `same_email_accounts`: how many of the day's voters share their normalised email with another
  of the day's voters (C.2: a Gmail address loses its dots, since Gmail ignores them).

A post is listed when it had at least `report_min_votes` votes that day and its new-account
share, concentration and surge each reach their threshold, or when `report_same_email` of its
voters share an email. The design gives neither the formulas nor the numbers: these are the
code's choices, and the numbers are settings.

Nothing acts on the report by itself (4.1.7: holding votes during an attack is an extension).
Each listed post is one `suspicious_votes` event, which table 4.10's metric counts; the event
holds no uid and no email, and no report is stored. The person on call sees the account groups by
computing the same report again with tools/void_accounts.py.

`post_report` is a pure function, plain data in and out, like Scoring, so the tests can drive it
without a store; `DailyReports` reads what it needs and calls it.
"""

from dataclasses import dataclass
from datetime import date, datetime

from ..adapters.store import UserRecord, VoteRecord
from ..settings import Settings
from ..times import day_of
from .base import UseCase

# C.2: the only domain whose addresses are folded; Gmail ignores the dots of the local part.
GMAIL = "gmail.com"
# A post with fewer votes on the day has nothing to report.
FEWEST_VOTES = 2


def normalised_email(email: str) -> str:
    """The email as the report compares it (C.2): lowercased, and a gmail.com address without the
    dots of its local part. Nothing else is folded."""
    address = email.strip().lower()
    local, at, domain = address.rpartition("@")
    if at and domain == GMAIL:
        return f"{local.replace('.', '')}@{domain}"
    return address


@dataclass(frozen=True)
class DayVote:
    """One vote cast on the reported day, as the report needs it: the account (None for a vote
    without one), Real or Fake, whether the account is new now, and its email (None when the
    account has no record)."""

    uid: str | None
    choice: str
    new: bool = False
    email: str | None = None


@dataclass(frozen=True)
class PostReport:
    """The four quantities of one post on one day, whether the post is listed, and the account
    groups the person on call looks at: the new accounts on the side most votes took, and the
    accounts that share an email with another voter of the day."""

    day: str
    post_id: str
    votes: int
    new_share: float
    surge: float
    concentration: float
    same_email_accounts: int
    listed: bool
    new_on_majority: tuple[str, ...] = ()
    same_email: tuple[str, ...] = ()

    def event_fields(self) -> dict:
        """The fields of the `suspicious_votes` event: the day, the post and the four quantities,
        never a uid or an email."""
        return {
            "day": self.day,
            "post_id": self.post_id,
            "votes": self.votes,
            "new_share": round(self.new_share, 3),
            "surge": round(self.surge, 3),
            "concentration": round(self.concentration, 3),
            "same_email_accounts": self.same_email_accounts,
        }


# ------------------------------------------------------------------ the four quantities


def new_share(votes: list[DayVote]) -> float:
    """The share of the votes cast by new accounts."""
    return sum(1 for vote in votes if vote.new) / len(votes)


def surge(votes_today: int, votes_before: int, days_before: int) -> float:
    """The day's votes over the earlier daily rate: the votes before the day over the days before
    it since the first check, never less than one vote a day. With no day before, the rate is that
    floor, so the surge is the day's number of votes."""
    rate = votes_before / days_before if days_before > 0 else 0.0
    return votes_today / max(rate, 1.0)


def concentration(votes: list[DayVote]) -> float:
    """The larger of the Real and Fake counts over their sum."""
    real = sum(1 for vote in votes if vote.choice == "real")
    return max(real, len(votes) - real) / len(votes)


def sharing_an_email(votes: list[DayVote]) -> list[str]:
    """The voters whose normalised email another voter of the same list also has, sorted."""
    by_email: dict[str, list[str]] = {}
    for vote in votes:
        if vote.uid and vote.email:
            by_email.setdefault(normalised_email(vote.email), []).append(vote.uid)
    return sorted(uid for uids in by_email.values() if len(uids) > 1 for uid in uids)


def new_on_majority(votes: list[DayVote]) -> list[str]:
    """The new accounts among the voters of the side with more votes (both sides on a tie),
    sorted."""
    real = sum(1 for vote in votes if vote.choice == "real")
    fake = len(votes) - real
    sides = {"real"} if real > fake else {"fake"} if fake > real else {"real", "fake"}
    return sorted(vote.uid for vote in votes if vote.new and vote.uid and vote.choice in sides)


def is_listed(
    votes: int,
    share: float,
    surge_now: float,
    concentrated: float,
    same_email_accounts: int,
    settings: Settings,
) -> bool:
    """The two ways onto the report: enough votes, mostly from new accounts, on one side, and
    well over the earlier rate; or enough voters sharing an email."""
    crowded = (
        votes >= settings.report_min_votes
        and share >= settings.report_new_share
        and concentrated >= settings.report_concentration
        and surge_now >= settings.report_surge
    )
    return crowded or same_email_accounts >= settings.report_same_email


def post_report(
    day: str,
    post_id: str,
    votes: list[DayVote],
    votes_before: int,
    days_before: int,
    settings: Settings,
) -> PostReport | None:
    """The report of one post on `day` from its votes of that day, the number of its votes cast
    before that day and the number of days before it since the post's first check. None for a post
    with fewer than two votes that day."""
    if len(votes) < FEWEST_VOTES:
        return None
    share = new_share(votes)
    surge_now = surge(len(votes), votes_before, days_before)
    concentrated = concentration(votes)
    sharing = sharing_an_email(votes)
    return PostReport(
        day=day,
        post_id=post_id,
        votes=len(votes),
        new_share=share,
        surge=surge_now,
        concentration=concentrated,
        same_email_accounts=len(sharing),
        listed=is_listed(len(votes), share, surge_now, concentrated, len(sharing), settings),
        new_on_majority=tuple(new_on_majority(votes)),
        same_email=tuple(sharing),
    )


# ------------------------------------------------------------------ the use case


def day_of_stamp(moment: str) -> str:
    """The Malaysian day of a time as the store keeps it."""
    return day_of(datetime.fromisoformat(moment.replace("Z", "+00:00")))


def days_between(first: str, last: str) -> int:
    """How many days lie from `first` up to, not including, `last`; never below zero."""
    return max(0, (date.fromisoformat(last) - date.fromisoformat(first)).days)


class DailyReports(UseCase):
    """Reads what the report needs, one post at a time: the post (for its first check), its votes
    (one query) and the account of each of the day's voters, read once per run however many
    posts it voted on. It writes nothing."""

    def report(self, day: str, accounts: dict | None = None) -> list[PostReport]:
        """The listed posts of `day`, in post order. `accounts` keeps the accounts read so far, so
        a run over several days reads each account once."""
        accounts = {} if accounts is None else accounts
        post_ids = sorted({entry.post_id for entry in self.store.history_on_day(day, "votes")})
        reports = [self._post_report(day, post_id, accounts) for post_id in post_ids]
        return [report for report in reports if report is not None and report.listed]

    def log_days(self, days: list[str]) -> int:
        """Table 4.10: one `suspicious_votes` event per listed post of each day, in date order.
        Returns how many posts were listed."""
        accounts: dict = {}
        listed = 0
        for day in days:
            for report in self.report(day, accounts):
                self.metrics.event("suspicious_votes", **report.event_fields())
                listed += 1
        return listed

    def _post_report(self, day: str, post_id: str, accounts: dict) -> PostReport | None:
        record = self.store.get_post(post_id)
        if record is None or record.score is None:
            return None
        votes = self.store.votes_of_post(post_id)
        today = [vote for vote in votes if day_of_stamp(vote.cast_at) == day]
        before = sum(1 for vote in votes if day_of_stamp(vote.cast_at) < day)
        first_day = day_of_stamp(record.post["first_checked_at"])
        day_votes = [self._day_vote(vote, accounts) for vote in today]
        return post_report(
            day, post_id, day_votes, before, days_between(first_day, day), self.settings
        )

    def _day_vote(self, vote: VoteRecord, accounts: dict) -> DayVote:
        """The vote with what the report needs of its account, read once per run."""
        if not vote.uid:
            return DayVote(None, vote.choice)
        if vote.uid not in accounts:
            accounts[vote.uid] = self.store.get_user(vote.uid)
        account = accounts[vote.uid]
        # A deleted account (a tombstone) or one without a record has no email and is not new.
        if not isinstance(account, UserRecord):
            return DayVote(vote.uid, vote.choice)
        new = self.pipeline.crowd.is_new(account.r, account.s)
        return DayVote(vote.uid, vote.choice, new, account.email)
