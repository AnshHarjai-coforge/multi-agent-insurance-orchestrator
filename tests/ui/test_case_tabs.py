from src.ui.case_tabs import marked_statement, score_bar


def _margins(chart):
    """Return the grey borderline margins the score bar draws."""
    return chart["series"][0]["markArea"]["data"]


# ---------- score_bar ----------


def test_score_bar_approve_margin_covers_only_the_top_of_the_approve_band():
    # approve_max 39 and margin 3: scores 37, 38 and 39 are borderline.
    chart = score_bar(50, 0, 100, 39, 65, 3)

    assert _margins(chart)[0] == [{"xAxis": 37}, {"xAxis": 40}]


def test_score_bar_deny_margin_covers_only_the_bottom_of_the_deny_band():
    # deny_min 65 and margin 3: scores 65, 66 and 67 are borderline.
    chart = score_bar(50, 0, 100, 39, 65, 3)

    assert _margins(chart)[1] == [{"xAxis": 65}, {"xAxis": 68}]


def test_score_bar_axis_runs_over_the_policy_score_range():
    chart = score_bar(50, 0, 200, 39, 65, 3)

    assert chart["xAxis"] == {"type": "value", "min": 0, "max": 200}


def test_score_bar_deny_band_ends_at_the_policy_score_max():
    chart = score_bar(50, 0, 200, 39, 65, 3)

    assert chart["series"][2]["data"] == [135]


# ---------- marked_statement ----------


def test_marked_statement_marks_a_quote_that_differs_in_case_and_line_breaks():
    # Python's evidence check accepts this quote: it ignores case and spacing.
    text = marked_statement(
        "I drive for Uber\non weekends", ["drive for uber on weekends"]
    )

    assert text == "I <mark>drive for Uber\non weekends</mark>"


def test_marked_statement_quote_inside_a_longer_quote_is_marked_once():
    text = marked_statement(
        "I was not at fault.", ["not at fault", "I was not at fault"]
    )

    assert text == "<mark>I was not at fault</mark>."


def test_marked_statement_same_quote_twice_is_marked_once():
    text = marked_statement("not at fault", ["not at fault", "not at fault"])

    assert text == "<mark>not at fault</mark>"


def test_marked_statement_quote_not_in_the_statement_marks_nothing():
    text = marked_statement("I was parked.", ["I was speeding"])

    assert text == "I was parked."


def test_marked_statement_escapes_html_in_the_statement():
    text = marked_statement("<b>Me</b> & co", ["me"])

    assert text == "&lt;b&gt;<mark>Me</mark>&lt;/b&gt; &amp; co"


def test_marked_statement_quote_with_special_characters_is_matched_as_written():
    text = marked_statement("It cost $5 (approx.)", ["$5 (approx.)"])

    assert text == "It cost <mark>$5 (approx.)</mark>"
