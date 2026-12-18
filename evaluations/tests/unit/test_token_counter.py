from types import SimpleNamespace as NS

from usage_tracking.token_counter import TokenCounter, from_response


def resp(i, o, cr=0, cc=0):
    return NS(usage=NS(input_tokens=i, output_tokens=o, cache_read_input_tokens=cr, cache_creation_input_tokens=cc))


def test_counts_all_buckets():
    u = from_response(resp(10, 5, 3, 2))
    assert (u.input_tokens, u.output_tokens, u.cache_read_tokens, u.cache_creation_tokens) == (10, 5, 3, 2)
    assert u.total_tokens == 20


def test_missing_usage_is_zero():
    assert from_response(NS()).total_tokens == 0


def test_none_cache_fields_are_zero():
    u = from_response(NS(usage=NS(input_tokens=4, output_tokens=1, cache_read_input_tokens=None,
                                  cache_creation_input_tokens=None)))
    assert u.total_tokens == 5


def test_counter_accumulates_across_calls():
    c = TokenCounter()
    c.add(resp(10, 5))
    c.add(resp(20, 10))
    assert c.calls == 2 and c.usage.total_tokens == 45
