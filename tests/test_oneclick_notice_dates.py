from datetime import datetime

from app.models import TZ
from windows.oneclick.notices import summarize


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


def test_same_day_clock_range_expires_at_the_last_time():
    for span in ['14:00—16:00', '下午2点至4点', '下午2点到16:00']:
        notice = summarize(f'讲座通知\n活动时间：2026年12月1日 {span}。', SENT)
        date, = notice['dates']
        assert date['value'] == '2026-12-01T14:00+08:00'
        assert date['end_value'] == '2026-12-01T16:00+08:00'
    notice = summarize('海报大赛通知\n报名时间：2026年12月1日 09:00-17:00。', SENT)
    date, = notice['dates']
    assert (date['label'], date['value']) == ('报名截止', '2026-12-01T17:00+08:00')
