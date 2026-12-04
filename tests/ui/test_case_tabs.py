from src.ui.case_tabs import score_bar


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
