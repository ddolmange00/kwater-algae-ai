from greenalgae.flight import select_airborne


def test_keeps_multiple_airborne_runs_on_same_day():
    records = []
    records.extend(
        (f"old-{i}", 18.0)
        for i in range(3)
    )
    records.extend(
        (f"first-{i}", 507.0)
        for i in range(79)
    )
    records.extend(
        (f"second-{i}", 509.0)
        for i in range(140)
    )
    records.append(("ground", 83.0))

    selected, report = select_airborne(records)

    assert len(selected) == 219
    assert selected[0] == "first-0"
    assert selected[-1] == "second-139"
    assert report == {
        "low_altitude": 4,
        "missing_metadata": 0,
    }


def test_reports_missing_altitude_without_silently_accepting_it():
    selected, report = select_airborne([
        ("flight-a", 507.0),
        ("unknown", None),
        ("ground", 83.0),
    ])

    assert selected == ["flight-a"]
    assert report == {"low_altitude": 1, "missing_metadata": 1}
