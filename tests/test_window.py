from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from jobagent.window import OperatingWindow

IST = ZoneInfo("Asia/Kolkata")
W = OperatingWindow(IST, time(6, 0), time(0, 0))


def at(h, m=0, s=0, day=27):
    return datetime(2026, 11, day, h, m, s, tzinfo=IST)


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (at(5, 59, 59), False),
        (at(6, 0), True),
        (at(12, 0), True),
        (at(23, 59, 59), True),
        (at(0, 0), False),
        (at(0, 30), False),
        (at(3, 0), False),
    ],
)
def test_contains(moment, expected):
    assert W.contains(moment) is expected


def test_utc_input_is_converted():
    # 00:30 UTC == 06:00 IST
    assert W.contains(datetime(2026, 11, 27, 0, 30, tzinfo=ZoneInfo("UTC"))) is True
    assert W.contains(datetime(2026, 11, 27, 0, 29, 59, tzinfo=ZoneInfo("UTC"))) is False


def test_naive_datetime_rejected():
    with pytest.raises(ValueError):
        W.contains(datetime(2026, 11, 27, 12, 0))


def test_next_open_when_closed_overnight():
    assert W.next_open(at(2, 0)) == at(6, 0)
    assert W.next_open(at(0, 0)) == at(6, 0)


def test_next_open_when_already_open_returns_now():
    assert W.next_open(at(23, 59)) == at(23, 59)


def test_next_close_is_midnight_of_next_day():
    close = W.next_close(at(15, 0))
    assert close == at(0, 0, day=28)
    assert close - at(15, 0) == timedelta(hours=9)


def test_next_close_none_when_closed():
    assert W.next_close(at(3, 0)) is None


def test_non_wrapping_window():
    w = OperatingWindow(IST, time(9, 0), time(17, 0))
    assert w.contains(at(9, 0)) and w.contains(at(16, 59)) and not w.contains(at(17, 0))
    assert w.next_close(at(10, 0)) == at(17, 0)
    assert w.next_open(at(18, 0)) == at(9, 0, day=28)


def test_wrapping_window_past_midnight():
    w = OperatingWindow(IST, time(22, 0), time(2, 0))
    assert w.contains(at(23, 0)) and w.contains(at(1, 0)) and not w.contains(at(2, 0))
    assert w.next_close(at(23, 0)) == at(2, 0, day=28)
    assert w.next_close(at(1, 0)) == at(2, 0)
