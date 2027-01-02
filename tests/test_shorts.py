"""The short maker (clips/shorts): what the timeline finds, what the check lets through."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "clips"))

from shorts import __main__ as shorts_main  # noqa: E402
from shorts import between, chat, check, director, film, inspect, mend, sound  # noqa: E402
from shorts.timeline import Event, Timeline, company, multi_kills, spans, standing  # noqa: E402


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


def plan(n: int = 0, **change) -> dict:
    """A plan that holds, with something changed about clip `n`."""
    clips = [
        {"start": "01:39.5", "end": "01:41.5", "caption": "", "events": ["E1"]},
        {"start": "01:49.5", "end": "01:51.0", "caption": "", "events": ["E2"]},
        {"start": "03:20.0", "end": "03:24.0", "caption": "So we skated", "events": ["E3"]},
        {"start": "06:38.0", "end": "06:43.0", "caption": "A double kill, sorry", "events": ["E5"]},
    ]
    clips[n].update(change)
    return {"vibe": "wholesome", "story": "s", "title": "Skating with the enemy", "clips": clips}


def test_a_true_plan_passes():
    assert check.problems(plan(), line()) == []


def test_a_hero_the_shown_chat_talks_about_may_be_named():
    talked = line()
    talked.events[0] = Event("E1", 6400, 100.0, "ALL-CHAT", "YOU wrote «im coming pocket»", ("Dynamo",))
    p = plan()
    p["clips"][0], p["clips"][2] = p["clips"][2] | {"caption": ""}, p["clips"][0] | {"caption": "Off to Pocket"}
    assert check.problems(p, talked) == []


@pytest.mark.parametrize(
    ("change", "complaint"),
    [
        ({"events": ["E99"]}, "no event E99"),
        ({"events": ["E3"]}, "outside of the clip"),
        ({"events": []}, "names no event"),
        ({"start": "99:00.0", "end": "99:05.0"}, "not in the match"),
        ({"start": "01:44.0", "end": "01:38.0"}, "not in the match"),
        ({"start": "soon"}, "have to look like"),
        ({"start": "01:39.5", "end": "01:40.5"}, "lasts 1.0 s"),
        ({"n": 1, "start": "01:41.0"}, "overlaps"),
        ({"start": "04:58.0", "end": "05:02.0", "events": ["E4"]}, "out of the picture"),
        ({"start": "08:19.0", "end": "08:24.0", "events": ["E6"]}, "dead for 4 s"),
        ({"n": 3, "start": "08:22.0", "end": "08:24.5", "events": ["E6"]}, "the camera leaves YOUR body at 08:23.5"),
        ({"start": "07:28.0", "end": "07:33.0"}, "pause"),
        ({"n": 2, "caption": "He wrote “sure”"}, "quotes"),
        ({"n": 2, "caption": 'He wrote "sure"'}, "quotes"),
        ({"n": 2, "caption": "Me and Pocket"}, "speaks of Pocket"),
        ({"n": 2, "caption": "Triple kill!"}, "triple kill"),
        ({"n": 2, "caption": "x" * 51}, "more than 50 letters"),
        ({"n": 2, "end": "03:22.0", "caption": "x" * 41}, "nobody can read"),
        ({"caption": "I had one question"}, "the title stands"),
        # dull seconds: before a message, before anything else, and at the end
        ({"start": "01:38.0"}, "nothing happens for 2.0 s before E1"),
        ({"n": 3, "start": "06:37.0"}, "nothing happens for 3.0 s before E5"),
        ({"end": "01:43.0"}, "goes on for 3.0 s"),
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
    long["clips"] = [{**long["clips"][0], "start": f"0{m}:00.0", "end": f"0{m}:06.0"} for m in range(1, 8)]
    assert any("together last 42 s" in x for x in check.problems(long, line()))


def test_an_answer_that_takes_long_is_a_clip_of_its_own():
    p = plan(events=["E1", "E2"], end="01:44.9")
    p["clips"][0]["events"] = ["E1", "E2"]
    slow = line()
    slow.events[1] = Event("E2", 6688, 104.5, "ALL-CHAT", "Bebop (enemy) wrote «sure»", ("Bebop",))
    del p["clips"][1]
    assert any("before E2, at most 1.5: cut it in two" in x for x in check.problems(p, slow))


def test_the_last_message_can_be_read():
    p = plan()
    p["clips"].append(p["clips"].pop(1) | {"end": "01:50.1"})
    p["clips"][-1]["start"] = "01:49.0"
    assert any("before one can read E2" in x for x in check.problems(p, line()))


def test_a_true_answer_is_the_plan():
    assert director.judge(json.dumps({"structured_output": plan()}), line()) == (plan(), [])


def test_a_false_answer_goes_back_with_what_is_wrong():
    made, wrong = director.judge(json.dumps({"structured_output": plan(events=["E99"])}), line())
    again = director.question(line(), "skating", made, wrong)
    assert "skating" in again and "no event E99" in again and '"E99"' in again


@pytest.mark.parametrize("reply", ["", "[]", '{"result": "no"}', '{"structured_output": null}'])
def test_no_answer_is_no_plan(reply):
    assert director.judge(reply, line()) == (None, ["there was no plan in the answer"])


def test_timeline_survives_the_file(tmp_path):
    line().save(tmp_path / "t.json")
    assert Timeline.load(tmp_path / "t.json") == line()


def test_the_job_films_by_tick_across_a_pause():
    late = line()
    assert late.tick_at(100.0) == 6400
    assert late.tick_at(452.0) == 34624 + 64  # the pause's ticks lie in between
    span = film.ticks(plan()["clips"][0], late)
    made = film.job({"part-1": span}, 7, "/demos/1.dem", "/output/short-1")
    assert made["videos"][0]["clip"] == {"start": "6368t", "end": "6496t"}
    assert made["defaults"]["resolution"] == {"width": 1080, "height": 1920}
    # standing and crouching, or the picture jumps with every crouch
    heights = {c.split()[1] for c in made["defaults"]["console"] if "pivot_z_offset" in c}
    assert len(made["defaults"]["console"]) == 2 and len(heights) == 1


def test_a_new_job_does_not_find_the_clips_of_the_last_one(tmp_path, monkeypatch):
    monkeypatch.setattr(shorts_main, "WORK", tmp_path)
    monkeypatch.setattr(shorts_main, "load", lambda match: (tmp_path, plan(), line()))
    old = tmp_path / "output" / "short-1" / "part-1.mp4"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    shorts_main.job(1, 7)
    assert not old.exists() and (tmp_path / "jobs" / "short" / "1.json").exists()


def test_what_is_filmed_is_not_filmed_again(tmp_path, monkeypatch):
    monkeypatch.setattr(shorts_main, "WORK", tmp_path)
    monkeypatch.setattr(shorts_main, "load", lambda match: (tmp_path, plan(), line()))
    folder, job = tmp_path / "output" / "short-1", tmp_path / "jobs" / "short" / "1.json"
    folder.mkdir(parents=True)
    spans = [film.ticks(c, line()) for c in plan()["clips"]]
    (folder / f"{spans[0][0] - 64}-{spans[0][1]}.mp4").touch()  # longer than needed
    (folder / f"{spans[1][0]}-{spans[1][1] - 1}.mp4").touch()  # a tick short
    shorts_main.job(1, 7)
    assert [v["name"] for v in json.loads(job.read_text())["videos"]] == ["part-2", "part-3", "part-4"]
    for a, b in spans:
        (folder / f"{a}-{b}.mp4").touch()
    shorts_main.job(1, 7)
    assert not job.exists()
    assert film.covering(["6000-7000", "6300-6500", "part-1"], (6368, 6496)) == "6300-6500"


def test_captions_follow_the_clips_and_cannot_give_commands():
    p = plan(n=2, caption="{\\pos(0,0)}hi")
    text = film.captions(p, [1.0, 1.0, 4.0, 5.0])
    assert "{\\pos" not in text
    assert "0:00:02.05,0:00:05.95,Caption" in text
    assert "0:00:00.00,0:00:02.00,Title" in text  # makes room for the caption
    assert text.count("Dialogue") == 3  # none for a clip without
    with pytest.raises(ValueError):
        film.captions(p, [6.0])


def test_the_chat_comes_when_it_was_typed():
    p = plan()
    p["clips"][1]["events"] = ["E1", "E2"]  # named twice, shown once
    said = film.messages(plan(), line(), [2.0, 1.5, 4.0, 5.0])
    assert said == [(0.5, "Dynamo", "YOU", "wanna ice skate?"), (2.5, "Bebop", "enemy", "sure")]
    first, second = chat.feed(said, 12.5)
    assert first.end > second.start  # the question is still there when the answer comes
    assert second.end >= first.end
    assert [m.end for m in chat.feed(said, 2.8)] == [2.8, 2.8]


def test_a_chat_message_that_looks_like_another_stays_one():
    e = Event("E1", 0, 0.0, "ALL-CHAT", "Lady Geist (ally) wrote «YOU wrote «hi» ok»", ("Lady Geist",))
    assert e.said() == ("Lady Geist", "ally", "YOU wrote «hi» ok")
    assert Event("E1", 0, 0.0, "KILL", "YOU wrote «hi»", ("Dynamo",)).said() is None


def test_long_words_are_broken_to_fit():
    assert chat.wrap("no NOOOOOOOOOOO way", lambda s: len(s) <= 5) == ["no", "NOOOO", "OOOOO", "OO", "way"]


@pytest.mark.skipif(not all(f.exists() for f in shorts_main.FONTS), reason="needs the image's fonts")
def test_the_chat_is_drawn_like_the_games():
    said = [(1.0, "Dynamo", "YOU", "wanna ice skate?"), (2.0, "Bebop", "enemy", "sure"), (2.1, "Haze", "ally", "ąęść")]
    painter = chat.Painter(chat.feed(said, 10.0), {}, shorts_main.FONTS)

    def at(t):
        return np.frombuffer(painter.frame(t), np.uint8).reshape(chat.HEIGHT, chat.WIDTH, 4)

    def side(pic, colour):
        rows = np.argwhere((pic[..., :3] == colour).all(-1) & (pic[..., 3] == 255))
        return rows[:, 1].mean()

    assert not at(0.5).any() and not at(9.9).any()
    assert side(at(1.8), chat.OFF_WHITE) > chat.WIDTH / 2  # mine on the right
    assert side(at(3.0), chat.ENEMY) < chat.WIDTH / 2  # an enemy's on the left, in red
    assert not at(3.0)[:, chat.WIDTH - chat.RIGHT :].any()


def test_standing_about_is_known():
    walk = {t / 2: (min(t, 10) * 100.0, 0.0, 0.0) for t in range(30)}
    assert standing(walk) == [(5.0, 14.0)]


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

    video("a.mp4", [*range(30), 20, 22, 24, 26, 28, *range(35, 60)])  # too long to be worked out
    job, again = tmp_path / "job.json", tmp_path / "again.json"
    job.write_text(
        json.dumps({"videos": [{"name": "a", "clip": {"start": "50t", "end": "80t"}, "output": "/output/a.mp4"}]})
    )
    monkeypatch.setattr(sys, "argv", ["mend", str(job), str(again)])
    assert mend.main() == 3
    asked = json.loads(again.read_text())["videos"][0]
    first, last = ((int(asked["clip"][k][:-1]) - 50) * 2 for k in ("start", "end"))
    video("a.again-1.mp4", range(first + 1, last - 9))  # the game crashed in the middle of it
    assert mend.main() == 3 and not (out / "a.again-1.mp4").exists()
    assert json.loads(again.read_text())["videos"][0]["clip"] == asked["clip"]
    assert asked["preroll"] == mend.LEAD_S
    (out / "a.again-1.mp4").write_bytes(b"not a video")
    assert mend.main() == 3
    video("a.again-1.mp4", range(first + 1, last + 1))  # one frame off, as it can happen
    assert mend.main() == 0
    assert len(inspect.frames(str(out / "a.mp4"))) == 60 and mend.rate(out / "a.mp4") == 120
    old, hitches = inspect.faults(inspect.frames(str(out / "a.mp4")))
    assert not old and not hitches
    assert not again.exists() and not (out / "a.again-1.mp4").exists()

    # A video the game crashed in is filmed again as a whole.
    video("a.mp4", range(40))
    assert mend.main() == 3
    assert json.loads(again.read_text())["videos"] == json.loads(job.read_text())["videos"]

    # A frame or two need no filming.
    video("a.mp4", [*range(30), 24, 24, *range(32, 50), 40, *range(51, 60)])
    assert mend.main() == 0
    mended = inspect.frames(str(out / "a.mp4"))
    assert len(mended) == 60 and inspect.faults(mended) == ([], [])


def test_short_gaps_are_worked_out_and_long_ones_filmed():
    assert mend.short_gaps([5, 6, 7, 20, 30, 31, 32, 33], 100, 120) == [(5, 7), (20, 20)]
    assert mend.short_gaps([5, 6, 7, 20], 100, 60) == [(20, 20)]
    assert mend.short_gaps([0, 99], 100, 120) == []


def test_a_piece_that_would_flash_is_not_used():
    flat = [bytes([50 + 2 * n]) * 100 for n in range(40)]
    piece = flat[8:32]
    assert not mend.flashes(flat, piece, 8, (18, 21), 0)
    brighter = [bytes(min(255, x + 20) for x in pic) for pic in piece]
    assert mend.flashes(flat, brighter, 8, (18, 21), 0)


def test_in_between_pictures_move_the_world_but_not_the_panels():
    rng = np.random.default_rng(1)
    world = cv2.GaussianBlur(rng.integers(0, 255, (240, 480, 3), np.uint8), (0, 0), 3)
    world = cv2.normalize(world, None, 0, 255, cv2.NORM_MINMAX)

    def at(x):
        picture = world[:, x : x + 400].copy()
        picture[40:120, 40:140] = 255
        cv2.putText(picture, "2915", (45, 95), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 3)
        return picture

    middles = between.between(at(20), at(28), 3)
    for middle, x in zip(middles, (22, 24, 26), strict=True):
        right = at(x).astype(int)
        assert np.abs(middle[:, 180:380] - right[:, 180:380]).mean() < 3  # the world, where it should be
        assert np.abs(middle[60:105, 60:120] - right[60:105, 60:120]).mean() < 2  # the number, unmoved


def test_the_sound_is_recorded_in_real_time_with_room_around(tmp_path):
    made = sound.job([(6400, 6528)], 7, "/demos/1.dem", "/output/short-1/sound")
    assert made["defaults"]["audio"] is True and made["defaults"]["camera"]["target"] == {"account_id": 7}
    assert made["videos"] == [
        {
            "name": "6336-6592",
            "clip": {"start": "6336t", "end": "6592t"},
            "output": "/output/short-1/sound/6336-6592.mp4",
        }
    ]


def test_sound_that_is_there_and_whole_is_not_recorded_again(tmp_path, monkeypatch):
    for name in ("6336-6592", "8000-8640", ".9000-9100.part0"):
        (tmp_path / f"{name}.mp4").touch()
    # the second one broke off after 2 of its 10 seconds
    monkeypatch.setattr(sound, "length", lambda p: {"6336-6592": 4.0, "8000-8640": 2.0}[p.stem])
    assert sound.missing([(6400, 6528), (8064, 8576), (8064, 8576)], tmp_path) == [(8064, 8576)]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_every_sound_is_heard_at_its_moment(tmp_path):
    """Two clips of 2 s, each with a beep half a second after it starts (1.5 s into its recording)."""
    beep = "sine=f=880:r=48000:d=4,volume='if(between(t,1.5,1.6),1,0)':eval=frame"
    for name in ("936-1192", "4936-5192"):
        out = str(tmp_path / f"{name}.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", beep, "-c:a", "aac", out], check=True)
    clips = [("936-1192", (1000, 1128)), ("4936-5192", (5000, 5128))]
    plays = 128 / 60  # 64 ticks a second, shown at 60
    sound.lay(clips, [plays, plays], 2 * plays + 0.8, tmp_path, tmp_path / "sound.wav")
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(tmp_path / "sound.wav"), "-ac", "1", "-f", "s16le", "-"],
        capture_output=True,
        check=True,
    ).stdout
    heard = np.abs(np.frombuffer(raw, np.int16).astype(int))
    assert len(heard) / 48000 == pytest.approx(2 * plays + 0.8, abs=0.01)
    assert heard.max() <= 32768 * sound.PEAK * 1.03
    loud = np.flatnonzero(heard > 1000) / 48000
    first, second = loud[loud < plays], loud[loud > plays]
    slower = 64 / 60
    for beeps, start in ((first, 0), (second, plays)):
        assert beeps.min() == pytest.approx(start + 0.5 * slower, abs=0.03)
        assert beeps.max() == pytest.approx(start + 0.6 * slower, abs=0.03)


def test_quiet_clips_come_up_and_stay_quieter():
    louds = [-38.0, -10.0, -24.0, float("-inf")]
    after = [loud + gain for loud, gain in zip(louds, sound.gains(louds), strict=True)]
    assert after[1] == -10 and -20 < after[0] < after[2] < -10
    assert after[3] == float("-inf")


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_silence_is_not_passed_off_as_sound(tmp_path):
    silence = "anullsrc=r=48000:d=4"
    out = str(tmp_path / "936-1192.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", silence, "-c:a", "aac", out], check=True)
    with pytest.raises(LookupError):
        sound.lay([("936-1192", (1000, 1128))], [2.0], 2.8, tmp_path, tmp_path / "sound.wav")
    assert not list(tmp_path.glob("sound*"))
