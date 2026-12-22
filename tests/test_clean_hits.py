"""Wrong kick and snare labels: hats over a ringing low end, and offbeat hats labelled as snares."""

import numpy as np
import pytest

from src import drum_hits as dh


def _features(low_rise, mid=-30.0, high=0.0):
    """One tested hit after ten loud reference hits (P90 = 0 dB in every band)."""
    def band(post, rise):
        return {"post": np.array([0.0] * 10 + [post]), "rise": np.array([40.0] * 10 + [rise])}
    return {"low": band(-5.0, low_rise), "mid": band(mid, 30.0), "noise": band(-1.0, 30.0), "high": band(high, 30.0)}


@pytest.mark.parametrize("rise,expected", [(3.2, {"hat"}), (4.9, {"hat"}), (9.4, {"kick", "hat"}), (45.0, {"kick", "hat"})])
def test_a_hat_over_a_ringing_low_end_is_not_a_kick(rise, expected):
    assert dh.classify_features(_features(rise))[0][-1] == expected


def test_the_larger_rise_is_only_asked_of_kicks_with_a_hat():
    assert dh.classify_features(_features(4.3, high=-30.0))[0][-1] == {"kick"}  # nothing else explains this hit
    assert dh.classify_features(_features(4.3, mid=0.0))[0][-1] == {"kick", "snare"}
