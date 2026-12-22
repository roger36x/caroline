"""Who stopped a turn. Every stop looks the same afterwards, so note it at the entry."""
import logging
import re

# A person asked for it. Anything else must not be taken for the user's decision.
USER = frozenset(('page', 'close_session', 'clear_child'))


def device(user_agent):
    text = str(user_agent or '')
    for name, pattern in (('iphone', r'iPhone'), ('ipad', r'iPad'), ('android', r'Android'),
                          ('mac', r'Macintosh'), ('windows', r'Windows')):
        if re.search(pattern, text):
            return name
    return 'script' if text else 'unknown'


def mark(ad, sid, source, **detail):
    """Call before ``ad.abort``. The first source wins; a trace line survives restarts."""
    try:
        _mark(ad, sid, source, detail)
    except Exception:
        logging.getLogger(__name__).exception('Stop source was not recorded')  # Never block a stop.


def _mark(ad, sid, source, detail):
    ctx = (getattr(ad, '_live', None) or {}).get(sid)
    if isinstance(ctx, dict):
        if ctx.get('aborted') or ctx.get('interrupt_source'):
            return
        ctx['interrupt_source'] = source
    trace = getattr(ad, '_trace', None)
    if callable(trace):
        trace(sid, {'ev': 'interrupt', 'source': source, 'live': isinstance(ctx, dict),
                    'seq': (ctx or {}).get('seq'),
                    **{key: str(value)[:40] for key, value in detail.items() if value}})


def by_user(ctx):
    return ctx.get('aborted') == 'recall' or ctx.get('interrupt_source') in USER
