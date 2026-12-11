"""Conservative calendar anchoring using the source statement's local offset."""
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta

_source = ContextVar('memory_temporal_source', default=None)
_prepared = ContextVar('memory_temporal_prepared', default=None)
_RELATIVE = re.compile(r'大后天|大前天|后天|前天|明天|昨天|今天')
_OFFSETS = {'大前天': -3, '前天': -2, '昨天': -1, '今天': 0, '明天': 1, '后天': 2, '大后天': 3}
_PLAN = re.compile(r'打算|计划|准备|预计|将要|将会|准备要|要搬|要去')
_DONE = re.compile(r'已经|已搬|已到|搬到了|搬去了|完成了')


@contextmanager
def temporal_source(text, observed_at):
    token = _source.set((text, observed_at))
    try:
        yield
    finally:
        _source.reset(token)


def source_now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


def current_prepared_temporal():
    return _prepared.get() or None


@contextmanager
def prepared_temporal(value):
    token = _prepared.set(value)
    try:
        yield
    finally:
        _prepared.reset(token)


def derive_temporal(content):
    if _prepared.get() is not None:
        return _prepared.get() or None
    source = _source.get()
    if source is None:
        from secureagent.agent.context import current_user_turn
        source = current_user_turn()
    text, observed_at = source if source else (content, source_now())
    if not isinstance(text, str) or not isinstance(observed_at, str):
        return None
    try:
        observed = datetime.fromisoformat(observed_at)
        if observed.tzinfo is None or observed.utcoffset() is None:
            return None
    except ValueError:
        return None
    terms = set(_RELATIVE.findall(text))
    # A candidate must preserve the very same expression as its source. Never
    # guess which date belongs to a candidate in an ambiguous statement.
    if len(terms) != 1:
        return None
    term = next(iter(terms))
    if term not in content:
        return None
    uncertain = re.search(r'不打算|不计划|没有计划|不会|取消|可能|也许|假如|如果|是否|吗|？|\?', text)
    state = 'unknown' if uncertain else ('planned' if _PLAN.search(text) else ('occurred' if _DONE.search(text) else 'unknown'))
    return {'observed_at': observed.isoformat(timespec='seconds'), 'expression': term,
            'event_date': (observed.date() + timedelta(days=_OFFSETS[term])).isoformat(),
            'state': state, 'timezone_basis': 'source_local_offset'}
