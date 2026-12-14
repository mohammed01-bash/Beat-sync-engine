import random
from pathlib import Path

import pytest

from src.video_builder import DEFAULT_MIN_CLIP_REMAIN, plan_segments

FPS = 30
A, B, C = Path("a.mp4"), Path("b.mp4"), Path("c.mp4")


def _marks(seconds):
    marks = [0]
    for s in seconds:
        marks.append(marks[-1] + round(s * FPS))
    return marks


def _summary(plans):
    return [(p.clip, round(p.start, 3), p.loop) for p in plans]


def test_default_min_clip_remain():
    assert DEFAULT_MIN_CLIP_REMAIN == 0.3


def test_cursor_continues_across_visits():
    plans = plan_segments(_marks([1, 2, 1, 2]), [A, B], {A: 10.0, B: 10.0}, FPS)
    assert _summary(plans) == [(A, 0.0, False), (B, 0.0, False), (A, 1.0, False), (B, 2.0, False)]


def test_short_remainder_skips_to_next_clip():
    plans = plan_segments(_marks([1] * 8), [A, B, C], {A: 2.5, B: 10.0, C: 10.0}, FPS)
    assert _summary(plans) == [
        (A, 0.0, False), (B, 0.0, False), (C, 0.0, False),
        (A, 1.0, False), (B, 1.0, False), (C, 1.0, False),
        (B, 2.0, False),  # A has only 0.5 s left -> skipped
        (C, 2.0, False),
    ]


def test_skipped_clip_is_never_restarted_mid_way():
    plans = plan_segments(_marks([1] * 4), [A, B, C], {A: 1.5, B: 10.0, C: 10.0}, FPS)
    assert [p.start for p in plans if p.clip == A] == [0.0]


def test_min_clip_remain_skips_tiny_tails():
    marks = _marks([0.1] * 6)
    durations = {A: 0.45, B: 10.0}
    plans = plan_segments(marks, [A, B], durations, FPS, min_clip_remain=0.3)
    # A has 0.25 s left after two visits (< 0.3) although a 0.1 s slot would fit
    assert _summary(plans)[:4] == [(A, 0.0, False), (B, 0.0, False), (A, 0.1, False), (B, 0.1, False)]
    assert _summary(plans)[4] == (A, 0.0, False)  # other clips used up -> A wraps, B keeps its cursor
    assert _summary(plans)[5] == (B, 0.2, False)
    no_min = plan_segments(marks, [A, B], durations, FPS, min_clip_remain=0.0)
    assert _summary(no_min)[4] == (A, 0.2, False)


def test_every_clip_used_up_wraps_to_zero():
    plans = plan_segments(_marks([1] * 6), [A, B], {A: 2.0, B: 2.0}, FPS)
    assert _summary(plans) == [(A, 0.0, False), (B, 0.0, False), (A, 1.0, False), (B, 1.0, False),
                               (A, 0.0, False), (B, 0.0, False)]


def test_single_clip_continues_then_wraps():
    plans = plan_segments(_marks([1, 1, 1, 1.5, 1]), [A], {A: 3.5}, FPS)
    assert [p.start for p in plans] == pytest.approx([0.0, 1.0, 2.0, 0.0, 1.5])


def test_long_clip_keeps_cursor_while_used_up_clip_wraps():
    plans = plan_segments(_marks([1] * 6), [A, B], {A: 2.5, B: 10.0}, FPS)
    assert _summary(plans) == [(A, 0.0, False), (B, 0.0, False), (A, 1.0, False), (B, 1.0, False),
                               (A, 0.0, False), (B, 2.0, False)]


def test_previous_clip_not_repeated_back_to_back():
    plans = plan_segments(_marks([1, 1, 1]), [A, B], {A: 0.5, B: 3.0}, FPS)
    # A can't cover a 1 s slot even from 0, so B is the only usable clip and continues
    assert _summary(plans) == [(B, 0.0, False), (B, 1.0, False), (B, 2.0, False)]


def test_segment_longer_than_every_clip_loops():
    plans = plan_segments(_marks([2.0, 2.0]), [A, B], {A: 1.0, B: 1.0}, FPS)
    assert _summary(plans) == [(A, 0.0, True), (B, 0.0, True)]


def test_loop_does_not_reset_other_cursors():
    plans = plan_segments(_marks([1, 3, 1]), [A, B], {A: 5.0, B: 2.0}, FPS)
    # 3 s slot: A (avoided, just played) is the only clip long enough -> A continues at 1.0
    assert _summary(plans) == [(A, 0.0, False), (A, 1.0, False), (B, 0.0, False)]


def test_zero_length_intervals_skipped():
    plans = plan_segments([0, 30, 30, 60], [A, B], {A: 10.0, B: 10.0}, FPS)
    assert [p.index for p in plans] == [0, 2] and [p.clip for p in plans] == [A, B]


def test_restart_clips_keeps_previous_behavior():
    marks = _marks([1] * 5)
    durations = {A: 2.5, B: 10.0}
    old = plan_segments(marks, [A, B], durations, FPS, restart_clips=True)
    assert _summary(old) == [(A, 0.0, False), (B, 0.0, False), (A, 1.0, False), (B, 1.0, False),
                             (A, 0.0, False)]
    new = plan_segments(marks, [A, B], durations, FPS)
    assert _summary(new)[4] == (A, 0.0, False)  # same here: A is used up in both modes
    three = {A: 2.5, B: 10.0, C: 10.0}
    marks7 = _marks([1] * 7)
    assert plan_segments(marks7, [A, B, C], three, FPS, restart_clips=True)[6].clip == A
    assert plan_segments(marks7, [A, B, C], three, FPS)[6].clip == B


@pytest.mark.parametrize("bad", [-0.1, float("nan"), float("inf")])
def test_invalid_min_clip_remain(bad):
    with pytest.raises(ValueError):
        plan_segments(_marks([1]), [A], {A: 2.0}, FPS, min_clip_remain=bad)


def test_shuffled_continuity_is_seamless_and_reproducible():
    clips = [A, B, C]
    durations = {A: 3.3, B: 5.1, C: 4.2}
    rnd = random.Random(0)
    lengths = [rnd.choice([0.2, 0.4, 0.5, 0.8, 1.0]) for _ in range(120)]
    marks = _marks(lengths)
    plans = plan_segments(marks, clips, durations, FPS, shuffle=True, rng=random.Random(7))
    assert plans == plan_segments(marks, clips, durations, FPS, shuffle=True, rng=random.Random(7))
    for prev, cur in zip(plans, plans[1:]):
        assert prev.clip != cur.clip  # every cut is visible
    ends = {}
    for p in plans:
        assert not p.loop
        seg = p.frames / FPS
        assert p.start + seg <= durations[p.clip] + 1e-6
        assert durations[p.clip] - p.start >= 0.3 - 1e-6
        if p.clip in ends:
            assert p.start == pytest.approx(ends[p.clip]) or p.start == 0.0  # continue or wrap
        ends[p.clip] = p.start + seg


def test_all_material_is_used_before_wrapping():
    durations = {A: 3.0, B: 3.0, C: 3.0}
    plans = plan_segments(_marks([0.5] * 18), [A, B, C], durations, FPS)
    assert all(p.start > 0 or i < 3 for i, p in enumerate(plans[:18]))
    assert sum(p.frames for p in plans) / FPS == pytest.approx(9.0)
    plans = plan_segments(_marks([0.5] * 19), [A, B, C], durations, FPS)
    assert plans[18].start == 0.0
