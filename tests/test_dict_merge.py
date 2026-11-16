from jobfinder.dict_merge import deep_merge


def test_nested_mappings_are_merged_key_by_key():
    base = {"search": {"locations": ["Paris"], "timeout": 10}, "storage": {"a": 1}}
    override = {"search": {"timeout": 30}}

    assert deep_merge(base, override) == {
        "search": {"locations": ["Paris"], "timeout": 30},
        "storage": {"a": 1},
    }


def test_keys_only_in_the_override_are_added():
    assert deep_merge({"a": 1}, {"b": {"c": 2}}) == {"a": 1, "b": {"c": 2}}


def test_lists_are_replaced_not_merged():
    assert deep_merge({"locations": ["Paris", "Lyon"]}, {"locations": ["Remote"]}) == {
        "locations": ["Remote"]
    }


def test_a_scalar_replaces_a_mapping_and_the_other_way_round():
    assert deep_merge({"a": {"b": 1}}, {"a": 2}) == {"a": 2}
    assert deep_merge({"a": 2}, {"a": {"b": 1}}) == {"a": {"b": 1}}


def test_an_explicit_null_replaces_the_default():
    assert deep_merge({"a": {"b": 1}}, {"a": None}) == {"a": None}


def test_an_empty_override_gives_a_copy_of_the_base():
    base = {"a": {"b": 1}}

    merged = deep_merge(base, {})

    assert merged == base
    assert merged is not base


def test_the_inputs_are_not_modified():
    base = {"a": {"b": 1}, "c": [1]}
    override = {"a": {"b": 2, "d": 3}}

    deep_merge(base, override)

    assert base == {"a": {"b": 1}, "c": [1]}
    assert override == {"a": {"b": 2, "d": 3}}
