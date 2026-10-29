"""Beta reputation engine (F7): turns a track record into a reputation between 0 and 1."""


def reputation(right, wrong):
    """Return the Beta reputation (right + 1) / (right + wrong + 2).

    For an author, right and wrong count posts that fact-checks rated true and false.
    For a voter, they count votes that matched and did not match the fact-check.
    With no record yet, the reputation is 0.5.
    """
    return (right + 1) / (right + wrong + 2)


def verdict_from_score(mapped_score):
    """Turn a fact-check's mapped score into "real", "fake" or None.

    75 and 90 mean true, 10 and 25 mean false. 50 is a mixed rating and None is a rating
    outside the table (decision 0002, D4); neither changes anyone's reputation.
    """
    if mapped_score is None:
        return None
    if mapped_score >= 75:
        return "real"
    if mapped_score <= 25:
        return "fake"
    return None


def judge_votes(votes, verdict, verdict_at):
    """Split the voters into those who matched the verdict and those who did not.

    votes is a list of (voter, choice, cast_at) tuples. Only votes cast before verdict_at
    count, so no one can raise their reputation by voting after the answer is out.
    Returns two lists of voters: (right_voters, wrong_voters).
    """
    right_voters = []
    wrong_voters = []
    if verdict is None:
        return right_voters, wrong_voters
    for voter, choice, cast_at in votes:
        if cast_at >= verdict_at:
            continue
        if choice == verdict:
            right_voters.append(voter)
        else:
            wrong_voters.append(voter)
    return right_voters, wrong_voters


def update_author(true_count, false_count, verdict):
    """Return the author's new (true_count, false_count) after a verdict on one of their posts."""
    if verdict == "real":
        return true_count + 1, false_count
    if verdict == "fake":
        return true_count, false_count + 1
    return true_count, false_count
