"""Beta reputation engine (F7): turns a track record into a reputation between 0 and 1."""


def reputation(right, wrong):
    """Return the Beta reputation (right + 1) / (right + wrong + 2).

    For an author, right and wrong count posts that fact-checks rated true and false.
    For a voter, they count votes that matched and did not match the fact-check.
    With no record yet, the reputation is 0.5.
    """
    return (right + 1) / (right + wrong + 2)
