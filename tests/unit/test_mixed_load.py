from scripts.mixed_load import exercise


def test_mixed_load(tmp_path):
    report = exercise(tmp_path / "load.sqlite", rounds=3, seed=100, interval=0)
    assert report["reads"] == 12
    assert report["writes"] == 3
    assert report["recovery"]["verified"]
    assert report["recovery"]["restore"]["rows"]["events"] == 103
