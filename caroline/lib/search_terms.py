"""Shared keyword parsing for Caroline's literal (non-semantic) searches.

Space-separated terms must all occur in the same document. Double quotes keep
an exact phrase together.
"""
import re

_TOKEN = re.compile(r'"([^"]+)"|(\S+)')


def split_terms(query, *, min_chars=1):
    """Return distinct terms in input order; quoted phrases stay one term.

    Terms shorter than ``min_chars`` are dropped unless nothing else remains.
    """
    terms, seen = [], set()
    for phrase, word in _TOKEN.findall(str(query or '')):
        term = ' '.join((phrase or word).split()).strip('"')
        key = term.casefold()
        if term and key not in seen:
            seen.add(key)
            terms.append(term)
    kept = [term for term in terms if len(term) >= min_chars]
    return kept or terms


def contains_all(text, terms):
    folded = str(text or '').casefold()
    return all(term.casefold() in folded for term in terms)


def first_hit(text, terms):
    """Earliest position of any term, for snippets; -1 when none occur."""
    folded = str(text or '').casefold()
    spots = [folded.find(term.casefold()) for term in terms]
    spots = [at for at in spots if at >= 0]
    return min(spots) if spots else -1
