"""Literal search terms shared across public search entry points."""
from search_terms import contains_all, first_hit, split_terms


def test_whitespace_quotes_order_and_casefolded_deduplication():
    assert split_terms('alpha\tBeta alpha "two words"') == ['alpha', 'Beta', 'two words']
    assert contains_all('Beta then alpha; two words', split_terms('alpha Beta "two words"'))
    assert not contains_all('alpha and two separate words', split_terms('alpha "two words"'))


def test_short_terms_and_empty_quotes():
    assert split_terms('的 蓝色方案', min_chars=2) == ['蓝色方案']
    assert split_terms('的 了', min_chars=2) == ['的', '了']
    assert split_terms('""') == []
    assert split_terms('"   "') == []


def test_first_hit_uses_earliest_matching_term():
    assert first_hit('Beta then alpha', ['alpha', 'beta']) == 0
    assert first_hit('no match', ['alpha']) == -1


def test_memory_deduplication_preserves_multiword_phrase(tmp_path):
    from memory_engine import commands, layout
    mem_root = str(tmp_path / 'memory')
    layout.ensure_instance(mem_root)
    commands.add(mem_root, 'example', 'fact', 'spaced', 'alpha beta', 'example body',
                 kind='fact', doc_type='glossary')
    commands.add(mem_root, 'example', 'fact', 'separated', 'alpha other beta', 'other body',
                 kind='fact', doc_type='glossary', force=True)
    assert commands._search_ids(mem_root, 'alpha beta', fields='summary') == ['spaced']
