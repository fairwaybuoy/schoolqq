"""Extract competition and schedule information from notice text."""
import re
from datetime import datetime

from app.dates import DATE_RE, TIME_RE, parse_moment

COMPETITION = re.compile(r'比赛|竞赛|大赛|商赛|联赛|选拔赛|杯[”」]|挑战杯|赛事|参赛|赛道|评选|文创征集|作品征集')
SCHEDULE = re.compile(r'班会|会议|讲座|培训|集合|签到|座谈|报到|体检|宣讲|活动|调课|补课|考试|缴费|交费|交材料|交作业|交表|提交|上交|报送')
SCHEDULE_NOTICE = re.compile(r'通知|安排|请|须|需|开始|时间|地点|参加|举办|举行|截止|截至|另行通知|待定')
NOTICE = re.compile(r'报名|投稿|征集|参赛|截止|选拔|提交|报名表|通知|赛道|举行|举办|比赛时间|开赛')
ONLINE = re.compile(r'线上.{0,10}(?:投稿|提交|参赛)|网上.{0,10}(?:投稿|提交|参赛)|发送至.{0,8}邮箱|邮箱.{0,8}(?:投稿|提交)|投稿.{0,8}邮箱|(?:邮件|发至|发送).{0,28}[\w.+-]+@')
AI = re.compile(r'AI.?辅助|AI.?创作|AIGC|人工智能|生成式|AI数字', re.I)
AI_PROHIBITED = re.compile(r'(?:禁止|不得|严禁|不允许).{0,16}(?:AI|人工智能)', re.I)
DEADLINE = re.compile(r'截止|截至|最迟|(?:[日号点时]|今天|明天|后天|今晚|\d{2}:\d{2})\s*(?:之前|前)')


def notice_date_range(clause, start_text, end_text, sent, section):
    if re.search(r'报名|投稿|征集时间|提交时间|交稿|截止|截至', clause):
        label = ('报名截止' if '报名' in clause else
                 '交作品截止' if re.search(r'投稿|作品|交稿', clause) else '截止时间')
    elif (SCHEDULE.search(clause) or re.search(r'举行|举办|比赛时间|比赛日期|初赛|复赛|决赛|开赛|日程安排', clause)
          or (section == 'schedule' and re.match(r'\s*(?:时间|日期|\d|今天|明天|后天)', clause))):
        label = '比赛时间' if section == 'competition' else '日程时间'
    else:
        return None
    start = parse_moment(start_text, sent, clause)
    if not start:
        return None
    # A short end such as “3日” belongs to the stated start month.
    end_token = DATE_RE.match(end_text).group()
    start_day = datetime.fromisoformat(start.value[:10])
    if re.fullmatch(r'\d{1,2}\s*[日号]', end_token):
        end_text = f'{start_day.year}年{start_day.month}月' + end_text
    elif '月' in end_token and '年' not in end_token:
        end_text = f'{start_day.year}年' + end_text
    end = parse_moment(end_text, sent, clause)
    if not end or end.value[:10] < start.value[:10] or (
            start.precision == end.precision == 'minute' and end.value < start.value):
        return None
    deadline = '截止' in label
    date = {'label': label, 'value': end.value if deadline else start.value,
            'uncertain': start.needs_confirmation or end.needs_confirmation, 'raw': clause.strip()[:180]}
    if not deadline:
        date['end_value'] = end.value
    return date


def range_texts(clause, matches):
    if len(matches) == 2:
        first, last = matches
        between = clause[first.end():last.start()].strip()
        if re.fullmatch(r'(?:(?:上午|下午|晚上|中午)?\s*\d{1,2}(?:[:：]\d{2}|点(?:半|\d{1,2}分)?))?\s*(?:至|到|[—–~～－-])', between):
            return clause[first.start():last.start()], clause[last.start():]
    elif len(matches) == 1:
        day = matches[0]
        clocks = list(TIME_RE.finditer(clause, day.end()))
        if len(clocks) == 2:
            first, last = clocks
            separator = clause[first.end():last.start()]
            if re.fullmatch(r'\s*(?:至|到|[—–~～－-])\s*(?:凌晨|早上|上午|中午|下午|晚上)?\s*', separator):
                end_clock = re.split(r'至|到|[—–~～－-]', clause[first.end():last.end()], maxsplit=1)[1].strip()
                # “下午2点到4点”共用时段，但“下午2点到16:00”已写明24小时制。
                period = re.search(r'(下午|晚上|中午)\s*\d', clause[day.end():first.end()])
                hour = re.match(r'(\d{1,2})', end_clock)
                if period and hour and int(hour[1]) < 12:
                    end_clock = period[1] + end_clock
                return clause[day.start():first.end()], day.group() + ' ' + end_clock
    return None


def summarize(text, sent):
    if COMPETITION.search(text):
        if not NOTICE.search(text):
            return None
        section, cue = 'competition', COMPETITION
    elif SCHEDULE.search(text) and (SCHEDULE_NOTICE.search(text) or DATE_RE.search(text)):
        section, cue = 'schedule', SCHEDULE
    else:
        return None

    title = next((line.strip('【】 \t📢') for line in text.splitlines()
                  if cue.search(line) and len(line.strip()) >= 2), '')
    title = re.sub(r'^(?:附件[：:]|关于开展|关于举办|重要通知[】 ]*)', '', title)
    if section == 'competition':
        named = re.search(r'^[^，,；;。！!：:\n]{3,90}?(?:大赛|竞赛|比赛|商赛|联赛|选拔赛|评选|征集活动|挑战杯)(?!的)', title)
        title = named.group() if named else title
    title = title[:88].strip('【】 ')
    if len(title) < 2:
        return None

    dates = {}
    deferred = re.compile(r'延至|延长|另行通知|待定|暂定|取消')
    for line in re.split(r'[。；;！!\n]', text):
        for clause in re.split(r'[，,]', line):
            if deferred.search(clause) or re.search(r'(?:发布|发文|印发|转发|落款)(?:日期|时间)\s*[:：]', clause):
                continue
            matches = list(DATE_RE.finditer(clause))
            endpoints = range_texts(clause, matches)
            if endpoints:
                span = notice_date_range(clause, *endpoints, sent, section)
                if span:
                    dates[(span['label'], span['value'], span.get('end_value'))] = span
                continue
            if len(matches) != 1:
                continue
            is_deadline = bool(DEADLINE.search(clause))
            if not is_deadline and re.search(r'报名(?:时间|日期|开始)|开始报名', clause):
                continue
            if not is_deadline and section == 'competition' and not re.search(
                r'比赛时间|竞赛时间|初赛|复赛|决赛|开赛|举行|举办|比赛日期', clause
            ):
                continue
            if not is_deadline and not (DATE_RE.fullmatch(clause.strip()) and section == 'schedule') and not re.search(r'时间|日期|参加|举行|举办|签到|开始|集合|上午|下午|晚[上间]|\d+[点:：]|^\s*20\d{2}年\d{1,2}月', clause) and not cue.search(clause):
                continue
            moment = parse_moment(clause, sent, clause)
            if moment is None:
                continue
            if is_deadline:
                label = ('报名截止' if '报名' in clause else '交作品截止'
                         if re.search(r'投稿|作品|交稿', clause) else '截止时间')
            else:
                label = '比赛时间' if section == 'competition' else '日程时间'
            dates[(label, moment.value)] = {
                'label': label, 'value': moment.value, 'uncertain': moment.needs_confirmation,
                'raw': clause.strip()[:180],
            }
    return {
        'section': section, 'title': title, 'dates': list(dates.values()),
        'online': section == 'competition' and bool(ONLINE.search(text))
        and not re.search(r'(?:不接受|不支持|禁止)线上(?:投稿|提交|参赛)', text),
        'ai': section == 'competition' and bool(AI.search(text)) and not AI_PROHIBITED.search(text),
        'text': text, 'sent': sent.isoformat(),
    }
