import threading
from datetime import date, datetime, timedelta
from unittest.mock import Mock

import pytest

from windows.oneclick import launcher


DAY = date(2026, 12, 1)
MIDNIGHT = datetime(2026, 12, 1, tzinfo=launcher.TZ)
GROUP = '10001'


def message(i, offset):
    return dict(group_id=GROUP, message_id=i, message_seq=i+100,
                time=int((MIDNIGHT + timedelta(seconds=offset)).timestamp()))


def read(monkeypatch, pages, start=None, end=None, previous=None):
    monkeypatch.setattr(launcher, 'PAGE_DELAY', 0)
    bridge = Mock()
    bridge.action.side_effect = [{'messages':page} for page in pages]
    result = []
    def collect(rows):
        result.extend(row[1] for row in rows)
    status, head = launcher.history(bridge, 'test', GROUP, collect, threading.Event(),
                                    lambda:False, start, end, previous)
    return result, status, head, bridge.action.call_args_list


@pytest.mark.parametrize(('start','end','expected'), [
    (DAY, DAY, ['2','3']),
    (DAY, None, ['2','3','4']),
    (None, DAY, ['1','2','3']),
    (None, None, ['1','2','3','4']),
])
def test_sending_day_bounds(monkeypatch, start, end, expected):
    rows = [message(1,-1), message(2,0), message(3,86399), message(4,86400)]
    actual, status, _, _ = read(monkeypatch, [rows,[]], start, end)
    assert actual == expected and status == 'available'


def test_incremental_pages_stop_at_last_seen_message(monkeypatch):
    one, two, three = message(1,0), message(2,10), message(3,20)
    _, _, head, _ = read(monkeypatch, [[one],[]])
    actual, status, _, calls = read(monkeypatch, [[three],[two,three],[one,two]], previous=head)
    assert actual == ['3','2'] and status == 'available'
    assert calls[-1].kwargs['message_seq'] == '2'


def test_repeated_anchor_is_bounded_and_reports_partial_coverage(monkeypatch):
    first = message(1,0)
    actual, status, _, calls = read(monkeypatch, [[first],[first],[first]])
    assert actual == ['1'] and status == 'partial'
    assert [call.kwargs['reverse_order'] for call in calls[1:]] == [True, False]
