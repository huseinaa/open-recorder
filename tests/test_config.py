import json

from open_recorder.config import Settings


def test_defaults_when_missing(tmp_path):
    s = Settings.load(tmp_path / "config.json")
    assert s.fps == 30 and s.encoder == "auto" and s.output_dir == ""
    assert s.path == tmp_path / "config.json"


def test_round_trip(tmp_path):
    path = tmp_path / "config.json"
    s = Settings.load(path)
    s.camera, s.mic_on, s.theme = "Cam", False, {"accent": "#E5484D"}
    s.save()
    again = Settings.load(path)
    assert again.camera == "Cam" and again.mic_on is False and again.theme == {"accent": "#E5484D"}


def test_wrong_types_and_unknown_keys_are_ignored(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"fps": "fast", "screen_on": 1, "bar_scale": 1, "nope": 3, "nvenc_cq": 23}))
    s = Settings.load(path)
    assert s.fps == 30           # not an int
    assert s.screen_on is True   # 1 is not a bool
    assert s.bar_scale == 1.0    # an int is fine for a float
    assert s.quality == 23       # the old key name is read


def test_broken_file_is_kept_aside(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("{not json")
    s = Settings.load(path)
    assert s.fps == 30
    assert (tmp_path / "config.broken.json").exists()


def test_recent_from_another_process_survives_a_save(tmp_path):
    path = tmp_path / "config.json"
    Settings.load(path).save()
    running = Settings.load(path)                      # the editor, open the whole time
    outside = Settings.load(path)                      # a skill registering a moved project
    outside.recent = {"B": 5.0}
    outside.save()
    running.editor = {"window": {"w": 1}}              # the editor saves something unrelated
    running.save()
    assert set(Settings.load(path).recent) == {"B"}


def test_recent_keeps_own_changes_when_merging(tmp_path):
    path = tmp_path / "config.json"
    first = Settings.load(path)
    first.recent = {"A": 1.0, "B": 2.0}
    first.save()
    running = Settings.load(path)
    outside = Settings.load(path)
    outside.recent = {**outside.recent, "C": 3.0}
    outside.save()
    running.recent = {"A": 9.0}                        # reopened A, deleted B
    running.save()
    assert Settings.load(path).recent == {"A": 9.0, "C": 3.0}
