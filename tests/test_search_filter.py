from jobfinder.search.filter import SearchFilter


def test_without_any_term_every_job_with_a_title_passes_the_title(make_job):
    assert SearchFilter().prefilter_title(make_job(title="Anything"))


def test_a_job_without_a_title_is_out_whatever_the_terms(make_job):
    assert not SearchFilter().prefilter_title(make_job(title=""))
    assert not SearchFilter().keep(make_job(title=""))


def test_the_title_must_have_a_keyword(make_job):
    search = SearchFilter(title_keywords=["python"])

    assert search.prefilter_title(make_job(title="Senior Python Developer"))
    assert not search.prefilter_title(make_job(title="Java Developer"))


def test_an_excluded_word_puts_the_title_out(make_job):
    search = SearchFilter(title_keywords=["developer"], exclude_keywords=["intern"])

    assert not search.prefilter_title(make_job(title="Developer Intern"))
    assert search.prefilter_title(make_job(title="Internal Tools Developer"))


def test_the_title_filter_ignores_the_location(make_job):
    search = SearchFilter(locations=["Paris"], exclude_keywords=["intern"])

    assert search.prefilter_title(make_job(title="Developer", location="London"))
    assert search.prefilter_title(make_job(title="Developer", location=""))
    assert not search.prefilter_title(make_job(title="Intern", location="Paris"))


def test_keep_asks_the_title_and_the_location(make_job):
    search = SearchFilter(
        locations=["Paris"], title_keywords=["developer"], exclude_keywords=["intern"]
    )

    assert search.keep(make_job(title="Developer", location="Paris, France"))
    assert not search.keep(make_job(title="Developer", location="London"))
    assert not search.keep(make_job(title="Designer", location="Paris"))
    assert not search.keep(make_job(title="Developer Intern", location="Paris"))


def test_keep_refuses_a_job_without_a_location_even_with_no_location_term(make_job):
    assert not SearchFilter().keep(make_job(location=None))
    assert SearchFilter().keep(make_job(location="Anywhere"))
