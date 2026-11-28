from backend.service.post_id import text_post_id, x_post_id


def test_x_links_in_any_form_give_one_id():
    for url in (
        "https://x.com/sample/status/1845000000000000000",
        "https://twitter.com/sample/status/1845000000000000000?s=20",
        "https://mobile.twitter.com/sample/status/1845000000000000000/photo/1",
    ):
        assert x_post_id(url) == "x:1845000000000000000"
    assert x_post_id("https://x.com/home") is None


def test_text_ids_follow_the_spec():
    expected = "text:8ded1465c12100db2b83f79d4ba9920a67b0d6eedc6f6756aa5bc763de73fb1f"
    text = "From next month all city buses will be free on weekends, the council confirmed today."
    assert text_post_id(text) == expected
    assert text_post_id(f"  {text}​\n") == expected
