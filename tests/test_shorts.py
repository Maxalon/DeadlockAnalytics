"""The short maker (clips/shorts): what the timeline finds, what the check lets through."""

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "clips"))

from shorts import check, director, film, inspect, mend  # noqa: E402
from shorts.timeline import Event, Timeline, company, multi_kills, spans  # noqa: E402


def line() -> Timeline:
    return Timeline(
        match_id=1,
        me="Dynamo",
        duration=600.0,
        won=True,
        teams={"mine": ["Dynamo", "Haze"], "theirs": ["Bebop", "Pocket"]},
        events=[
            Event("E1", 6400, 100.0, "ALL-CHAT", "YOU wrote «wanna ice skate?»", ("Dynamo",)),
            Event("E2", 7040, 110.0, "ALL-CHAT", "Bebop (enemy) wrote «sure»", ("Bebop",)),
            Event("E3", 12800, 200.0, "PEACE", "YOU and Bebop (enemy) stayed 3 m apart", ("Dynamo", "Bebop"), 210.0),
            Event("E4", 19200, 300.0, "KILL", "Haze (ally) killed Pocket (enemy)", ("Haze", "Pocket"), None, False),
            Event(
                "E5", 25600, 400.0, "MULTI", "DOUBLE KILL by YOU: Bebop, Pocket", ("Dynamo", "Bebop", "Pocket"), 404.0
            ),
            Event("E6", 32000, 500.0, "KILL", "Pocket (enemy) killed YOU, alone", ("Pocket", "Dynamo")),
        ],
        clock_ticks=[(0.0, 0), (450.0, 28800), (451.0, 34624)],
        dead=[(500.0, 530.0)],
        pauses=[450.0],
    )


def plan(**first) -> dict:
    clips = [
        {"start": "01:38.0", "end": "01:44.0", "caption": "I had one question", "events": ["E1"]},
        {"start": "01:48.0", "end": "01:52.0", "caption": "The Bebop said “sure”", "events": ["E2"]},
        {"start": "03:20.0", "end": "03:30.0", "caption": "So we skated", "events": ["E3"]},
        {"start": "06:38.0", "end": "06:46.0", "caption": "A double kill, sorry", "events": ["E5"]},
    ]
    clips[0].update(first)
    return {"vibe": "wholesome", "story": "s", "title": "Skating with the enemy", "clips": clips}


def test_a_true_plan_passes():
    assert check.problems(plan(), line()) == []


def test_a_hero_the_shown_chat_talks_about_may_be_named():
    talked = line()
    talked.events[0] = Event("E1", 6400, 100.0, "ALL-CHAT", "YOU wrote «im coming pocket»", ("Dynamo",))
    assert check.problems(plan(caption="Off to Pocket: “im coming pocket”"), talked) == []


@pytest.mark.parametrize(
    ("change", "complaint"),
    [
        ({"events": ["E99"]}, "no event E99"),
        ({"events": ["E3"]}, "outside of the clip"),
        ({"events": []}, "names no event"),
        ({"start": "99:00.0", "end": "99:05.0"}, "not in the match"),
        ({"start": "01:44.0", "end": "01:38.0"}, "not in the match"),
        ({"start": "soon"}, "have to look like"),
        ({"start": "01:39.5", "end": "01:41.0"}, "lasts 1.5 s"),
        ({"end": "01:49.0"}, "overlaps"),
        ({"start": "04:58.0", "end": "05:02.0", "events": ["E4"]}, "out of the picture"),
        ({"start": "08:19.0", "end": "08:27.0", "events": ["E6"]}, "dead for 7 s"),
        ({"start": "07:28.0", "end": "07:33.0"}, "pause"),
        ({"caption": "He wrote “never”"}, "nobody wrote"),
        ({"caption": 'He wrote "never"'}, "nobody wrote"),
        ({"caption": "Me and Pocket"}, "speaks of Pocket"),
        ({"caption": "Triple kill!"}, "triple kill"),
        ({"caption": "x" * 81}, "letters"),
        ({"caption": " "}, "letters"),
    ],
)
def test_what_did_not_happen_is_refused(change, complaint):
    assert any(complaint in p for p in check.problems(plan(**change), line()))


def test_number_of_clips_length_and_title():
    p = plan()
    p["clips"].pop()
    assert any("3 clips" in x for x in check.problems(p, line()))
    p = plan()
    p["title"] = "They said “goodbye”"
    assert any("title" in x for x in check.problems(p, line()))
    long = plan()
    long["clips"] = [{**long["clips"][0], "start": f"0{m}:00.0", "end": f"0{m}:12.0"} for m in range(1, 6)]
    assert any("together last 60 s" in x for x in check.problems(long, line()))


class Claude:
    """Answers with the given plans, one after the other, and keeps what it was asked."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **request):
        self.asked.append(request)
        answer = self.answers.pop(0)
        stop, text = answer if isinstance(answer, tuple) else ("end_turn", json.dumps(answer))
        usage = SimpleNamespace(input_tokens=1, output_tokens=1)
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)], usage=usage)


def test_a_false_plan_goes_back_with_what_is_wrong():
    claude = Claude(plan(events=["E99"]), plan())
    assert director.direct(line(), "skating", claude, say=lambda _: None) == plan()
    assert "skating" in claude.asked[0]["messages"][0]["content"]
    assert "no event E99" in claude.asked[1]["messages"][-1]["content"]


def test_a_plan_that_stays_false_is_never_returned():
    with pytest.raises(director.NoPlan):
        director.direct(line(), "", Claude(*[plan(events=["E99"])] * director.TRIES), say=lambda _: None)


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_no_answer_is_no_plan(stop):
    with pytest.raises(director.NoPlan, match=stop):
        director.direct(line(), "", Claude((stop, "")), say=lambda _: None)


def test_a_malformed_answer_is_thrown_away():
    claude = Claude(("schema_enforcement_failed", json.dumps(plan(title="x"))), plan())
    assert director.direct(line(), "", claude, say=lambda _: None) == plan()


def test_timeline_survives_the_file(tmp_path):
    line().save(tmp_path / "t.json")
    assert Timeline.load(tmp_path / "t.json") == line()


def test_the_job_films_by_tick_across_a_pause():
    late = line()
    assert late.tick_at(100.0) == 6400
    assert late.tick_at(452.0) == 34624 + 64  # the pause's ticks lie in between
    made = film.job(plan(), late, 7, "/demos/1.dem", "/output/short-1")
    assert made["videos"][0]["clip"] == {"start": "6272t", "end": "6656t"}
    assert made["defaults"]["resolution"] == {"width": 1080, "height": 1920}


def test_captions_follow_the_clips_and_cannot_give_commands():
    p = plan(caption="{\\pos(0,0)}hi")
    text = film.captions(p, [6.0, 4.0, 10.0, 8.0])
    assert "{\\pos" not in text
    assert "0:00:06.10,0:00:09.95,Caption" in text
    with pytest.raises(ValueError):
        film.captions(p, [6.0])


def test_multi_kills_and_spans():
    kills = [(10.0, "a", "x"), (20.0, "a", "y"), (21.0, "b", "z"), (36.0, "a", "x")]
    assert multi_kills(kills) == [(10.0, 20.0, "a", ["x", "y"])]
    assert spans([0, 0.5, 1, 5, 5.5], 0.5, 1, 1) == [(0, 1)]


def test_company_needs_closeness_time_and_peace():
    times = [t / 2 for t in range(40)]
    still = {t: (0.0, 0.0, 0.0) for t in times}
    beside = {t: (100.0, 0.0, 0.0) for t in times}
    away = {t: (5000.0, 0.0, 0.0) for t in times}
    both = frozenset(("a", "b"))
    found = company({"a": still, "b": beside}, [("a", "b")], {})
    assert [(s, e) for s, e, *_ in found] == [(0.0, 19.5)]
    assert company({"a": still, "b": away}, [("a", "b")], {}) == []
    # A hit in the middle leaves no stretch that is long enough.
    assert company({"a": still, "b": beside}, [("a", "b")], {both: [9.0]}) == [] or all(
        e < 5.5 or s > 12.5 for s, e, *_ in company({"a": still, "b": beside}, [("a", "b")], {both: [9.0]})
    )


def moving(count: int) -> list[bytes]:
    """A bright bar that walks across the picture."""
    return [bytes(255 if x // 8 == i else 0 for x in range(400)) for i in range(count)]


def test_a_smooth_video_has_no_faults():
    pics = moving(40)
    assert inspect.faults(pics) == ([], [])
    assert inspect.verdict([], [], 40) == []


def test_an_old_picture_between_new_ones_is_found():
    pics = moving(40)
    pics[20] = pics[14]
    assert inspect.faults(pics)[0] == [20]
    assert inspect.verdict([20], [], 40)
    assert inspect.worst([3, 20, 21, 22], 24, 40) in range(0, 17)


def turning(steps: list[int]) -> list[bytes]:
    """A slope that moves by the given number of pixels from frame to frame."""
    at, pics = 0, []
    for step in steps:
        at += step
        pics.append(bytes(min(255, max(0, 2 * (x - at) + 100)) for x in range(400)))
    return pics


def test_a_frame_that_stands_still_before_a_jump_is_a_hitch():
    assert inspect.faults(turning([4] * 20 + [0, 8] + [4] * 18)) == ([], [20])


def test_a_player_who_stops_turning_is_not_a_hitch():
    assert inspect.faults(turning([4] * 20 + [0] + [4] * 19)) == ([], [])


def test_a_still_scene_is_not_a_fault():
    assert inspect.faults([bytes(400)] * 30) == ([], [])


def test_broken_clips_are_not_put_together(tmp_path, monkeypatch):
    from shorts import __main__ as steps

    pics = moving(40)
    pics[20] = pics[14]
    monkeypatch.setattr(inspect, "frames", lambda path: pics)
    monkeypatch.setattr(inspect, "sheet", lambda *a, **k: None)
    with pytest.raises(SystemExit, match="part-1.mp4: 1 of 40 frames"):
        steps.look([tmp_path / "part-1.mp4"], tmp_path)


def test_bad_frames_close_together_are_one_moment():
    assert mend.moments([300, 10, 12, 40]) == [(10, 40), (300, 300)]


def test_a_piece_starts_on_a_tick_and_has_good_frames_around():
    video = {"name": "a", "clip": {"start": "1000t", "end": "2000t"}, "output": "/output/x/a.mp4"}
    again, place = mend.piece(video, (101, 104), 2, 128)
    start, end = (int(again["clip"][k][:-1]) for k in ("start", "end"))
    assert again["output"] == place["piece"] == "/output/x/a.again-2.mp4"
    assert place["first"] == (start - 1000) * 2 <= 101 - mend.PAD
    assert (end - 1000) * 2 >= 105 + mend.PAD


def test_a_piece_that_is_a_frame_off_is_fitted_in_by_the_good_frames():
    truth = turning([4] * 60)
    whole = truth[:20] + [truth[14]] * 3 + truth[23:]
    for off in (-2, 0, 3):
        assert mend.slip(whole, truth[8 + off : 35 + off], 8, (20, 22)) == off


def test_a_mended_video_has_every_frame_once():
    truth = list(range(100))
    whole = truth[:20] + [0] * 3 + truth[23:70] + [0] + truth[71:]
    pieces = [(8, (20, 22), 1), (60, (70, 70), -1)]
    inputs = [whole, truth[9:36], truth[59:84]]
    assert [x for n, a, b in mend.cuts(100, pieces) for x in inputs[n][a:b]] == truth
    assert mend.cuts(10, [(-12, (0, 9), 0)]) == [(1, 12, 22)]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_a_broken_video_is_mended(tmp_path, monkeypatch):
    """A whole round with real files: found, asked for again, put in, in order."""
    monkeypatch.setattr(mend, "WORK", tmp_path)
    monkeypatch.setenv("DLR_FILM_FPS", "128")
    out = tmp_path / "output"
    out.mkdir()

    def video(name, numbers):
        raw = b"".join(bytes(min(255, max(0, 2 * (x - 4 * n) + 100)) for x in range(320)) * 180 for n in numbers)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "320x180", "-r", "120"]
            + ["-i", "-", "-c:v", "libx264", "-crf", "5", "-pix_fmt", "yuv420p", str(out / name)],
            input=raw,
            check=True,
        )

    video("a.mp4", [*range(30), 24, 24, *range(32, 60)])
    job, again = tmp_path / "job.json", tmp_path / "again.json"
    job.write_text(
        json.dumps({"videos": [{"name": "a", "clip": {"start": "50t", "end": "80t"}, "output": "/output/a.mp4"}]})
    )
    monkeypatch.setattr(sys, "argv", ["mend", str(job), str(again)])
    assert mend.main() == 3
    asked = json.loads(again.read_text())["videos"][0]
    first, last = ((int(asked["clip"][k][:-1]) - 50) * 2 for k in ("start", "end"))
    video("a.again-1.mp4", range(first + 1, last + 1))  # one frame off, as it can happen
    assert mend.main() == 0
    assert len(inspect.frames(str(out / "a.mp4"))) == 60 and mend.rate(out / "a.mp4") == 120
    assert not again.exists() and not (out / "a.again-1.mp4").exists()
