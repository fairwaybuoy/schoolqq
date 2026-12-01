from datetime import datetime

from windows.oneclick.launcher import TZ, summarize


SENT = datetime(2026, 11, 30, 10, tzinfo=TZ)


def test_registration_period_yields_its_deadline():
    notice = summarize('海报设计大赛\n报名时间：2026年12月1日至2026年12月5日。', SENT)
    assert [(d['label'], d['value']) for d in notice['dates']] == [('报名截止', '2026-12-05')]


def test_activity_range_keeps_both_ends_and_does_not_use_publication_or_signup_dates():
    notice = summarize('志愿者培训通知\n发布日期：2026年11月30日。报名时间：2026年12月1日。'
                       '活动时间：2026年12月12日 08:00 至14日 17:00。', SENT)
    date, = notice['dates']
    assert (date['label'], date['value'], date['end_value']) == (
        '日程时间', '2026-12-12T08:00+08:00', '2026-12-14T17:00+08:00')


def test_unrelated_dates_do_not_define_a_range():
    notice = summarize('培训通知\n活动时间由2026年12月12日改到2026年12月15日。', SENT)
    assert not any('end_value' in date for date in notice['dates'])
