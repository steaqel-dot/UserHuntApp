import itertools
import time

import pytest

from app.auth.init_data import InitDataError, sign, validate
from app.services import validation
from app.services.fragment import FragmentParseError, parse_lot_page, parse_search_page
from app.services.generator import Spec, candidates, matches, resume, spec_problem
from app.services.rarescore import rare_score

TOKEN = '123456:ABC'


def _raw(fields):
    from urllib.parse import urlencode

    f = dict(fields)
    f['hash'] = sign(f, TOKEN)
    return urlencode(f)


# ---------------- initData
def test_init_data_valid():
    raw = _raw(
        {
            'auth_date': str(int(time.time())),
            'user': '{"id":42,"first_name":"A"}',
            'start_param': 'ref_x',
        }
    )
    d = validate(raw, TOKEN, 3600)
    assert d.user.id == 42 and d.start_param == 'ref_x'


def test_init_data_tampered_and_expired():
    raw = _raw({'auth_date': str(int(time.time())), 'user': '{"id":42,"first_name":"A"}'})
    with pytest.raises(InitDataError):
        validate(raw.replace('42', '43'), TOKEN, 3600)
    with pytest.raises(InitDataError):
        validate(raw, 'other:token', 3600)
    old = _raw({'auth_date': str(int(time.time()) - 7200), 'user': '{"id":1,"first_name":"A"}'})
    with pytest.raises(InitDataError):
        validate(old, TOKEN, 3600)


def test_init_data_matches_aiogram_reference():
    from aiogram.utils.web_app import check_webapp_signature

    raw = _raw(
        {
            'auth_date': str(int(time.time())),
            'user': '{"id":7,"first_name":"Б"}',
            'signature': 'abc',
        }
    )
    assert check_webapp_signature(TOKEN, raw)
    assert validate(raw, TOKEN, 3600).user.first_name == 'Б'


# ---------------- validation
@pytest.mark.parametrize(
    'u,issue',
    [
        ('durov', None),
        ('abcd', None),
        ('abc', 'short'),
        ('1abcde', 'start'),
        ('abcde_', 'end'),
        ('ab__cd', 'double'),
        ('abc-de', 'chars'),
        ('a' * 33, 'long'),
    ],
)
def test_validation(u, issue):
    assert validation.issue(u) == issue


def test_normalize():
    assert validation.normalize(' https://t.me/Durov ') == 'durov'
    assert validation.normalize('@Durov') == 'durov'


# ---------------- rare score
def test_rare_score_bounds_and_order():
    for u in [
        'abcd',
        'durov',
        'a1b2c3d4e5',
        'x_y_z_w_q',
        'zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz',
    ]:
        assert 1 <= rare_score(u) <= 100
    assert rare_score('apple') > rare_score('xqzjw')
    assert rare_score('aaaaa') > rare_score('aqzpw')
    assert rare_score('melon') > rare_score('melon_1')
    assert rare_score('abcd') > rare_score('abcdefghij')


# ---------------- generator
@pytest.mark.parametrize(
    'filters,mode,pattern',
    [
        ({'length_min': 5, 'length_max': 6}, 'auto', None),
        ({'length_min': 5, 'length_max': 8, 'chars': 'digits'}, 'auto', None),
        (
            {
                'length_min': 6,
                'length_max': 7,
                'chars': 'mixed',
                'starts_with': 'ab',
                'ends_with': 'x',
            },
            'auto',
            None,
        ),
        ({'length_min': 5, 'length_max': 8, 'allow_underscore': True}, 'auto', None),
        ({'length_min': 4, 'length_max': 5, 'category': 'collectible'}, 'auto', None),
        ({'length_min': 5, 'length_max': 9, 'contains': 'cat'}, 'generator', 'word'),
        ({'length_min': 5, 'length_max': 7}, 'generator', 'pronounceable'),
        ({'length_min': 5, 'length_max': 7}, 'generator', 'repeat'),
        ({'length_min': 6, 'length_max': 8}, 'generator', 'word_number'),
        ({'length_min': 5, 'length_max': 9}, 'generator', 'short'),
    ],
)
def test_generator_respects_filters_and_is_deterministic(filters, mode, pattern):
    spec = Spec.from_filters(filters, mode, pattern)
    assert spec_problem(spec) is None
    a = list(itertools.islice(candidates(123, spec), 60))
    b = list(itertools.islice(candidates(123, spec), 60))
    assert a == b and len(a) == len(set(a)) and a
    for u in a:
        assert matches(u, spec), u
        assert validation.issue(u, spec.min_valid_len) is None
    # resume from cursor gives exactly the remaining stream
    assert list(itertools.islice(resume(123, spec, 20), 40)) == a[20:60]


def test_generator_exhausts_small_space():
    spec = Spec.from_filters({'length_min': 5, 'length_max': 5, 'starts_with': 'abcd'}, 'auto', None)
    assert len(list(candidates(1, spec))) == 26


def test_capacity_counts_the_stream_up_to_the_limit():
    from app.services.generator import Spec, candidates, capacity

    tiny = Spec.from_filters({'length_min': 5, 'length_max': 5, 'starts_with': 'zqxw'}, 'auto', None)
    assert capacity(7, tiny, 1000) == len(list(candidates(7, tiny))) <= 26
    wide = Spec.from_filters({'length_min': 6, 'length_max': 8}, 'auto', None)
    assert capacity(7, wide, 500) == 500


def test_spec_problems():
    assert spec_problem(Spec.from_filters({'length_min': 5, 'length_max': 5, 'starts_with': 'abcdef'}, 'auto', None))
    assert spec_problem(Spec.from_filters({'length_min': 5, 'length_max': 6, 'starts_with': '1a'}, 'auto', None))


# ---------------- fragment parser (synthetic markup modelled on fragment.com; verified live by `cli selftest`)
LOT = """<html><head><title>@{u} – Fragment</title></head><body><main><section class="tm-section">
<div class="tm-section-header"><h1 class="tm-section-header-domain"><span class="subdomain">@{u}</span></h1>
<span class="tm-section-header-status {cls}">{text}</span></div>
<div class="tm-section-bid-info"><div class="table-cell-value tm-value icon-before icon-ton">{price}</div></div>
<div class="tm-section-countdown-wrap"><time datetime="2026-12-24T12:00:00+00:00">x</time></div>
</section></main></body></html>"""


@pytest.mark.parametrize(
    'cls,text,status',
    [
        ('tm-status-avail', 'On auction', 'auction'),
        ('tm-status-avail', 'For sale', 'for_sale'),
        ('tm-status-avail', 'Available', 'available'),
        ('tm-status-taken', 'Sold', 'sold'),
        ('tm-status-taken', 'Taken', 'taken'),
        ('tm-status-unavail', 'Unavailable', 'unavailable'),
    ],
)
def test_fragment_lot(cls, text, status):
    info = parse_lot_page(LOT.format(u='crypto', cls=cls, text=text, price='42,000'), 'crypto')
    assert info.status == status
    if status in ('auction', 'for_sale', 'available', 'sold'):
        assert info.price_ton == '42000'
    if status == 'auction':
        assert info.ends_at.startswith('2026-12-24')


def test_fragment_unrecognised_markup_is_not_guessed():
    with pytest.raises(FragmentParseError):
        parse_lot_page('<html><body><h1>Something new</h1></body></html>', 'crypto')
    with pytest.raises(FragmentParseError):
        parse_lot_page(
            LOT.format(u='other', cls='tm-status-avail', text='Available', price='1'),
            'crypto',
        )


def test_fragment_search_page():
    html = """<table class="tm-table"><tbody>
    <tr class="tm-row-selectable"><td><a href="/username/abcd" class="table-cell">@abcd</a></td>
    <td><div class="table-cell-value tm-value icon-before icon-ton">1,234</div></td>
    <td><div class="table-cell-status-thin thin-only tm-status-avail">For sale</div></td></tr></tbody></table>"""
    assert parse_search_page(html, 'abcd').status == 'for_sale'
    assert parse_search_page(html, 'abcd').price_ton == '1234'
    assert parse_search_page(html, 'zzzz').status == 'unavailable'


async def test_tme_prefilter_only_ever_says_taken():
    import httpx

    from app.services.tme import TmeClient, is_taken_page

    taken = '<div class="tgme_page"><div class="tgme_page_title" dir="auto"><span dir="auto">Pavel Durov</span></div><div class="tgme_page_extra">@durov</div></div>'
    empty = '<div class="tgme_page"><div class="tgme_page_description">If you have <strong>Telegram</strong>, you can contact <a>@nobody</a> right away.</div></div>'
    assert is_taken_page(taken) is True
    assert is_taken_page(empty) is False
    assert is_taken_page('<div class="tgme_page_title"> </div>') is False

    pages = {
        '/durov': (200, taken),
        '/nobody': (200, empty),
        '/limited': (429, ''),
        '/broken': (500, ''),
    }

    def handler(req: httpx.Request):
        code, body = pages[req.url.path]
        return httpx.Response(code, text=body)

    t = TmeClient(client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert await t.taken('durov') is True
    assert await t.taken('nobody') is None  # unknown -> goes to MTProto, never "free"
    assert await t.taken('broken') is None
    assert await t.taken('limited') is None
    assert t.paused and await t.taken('durov') is None  # backs off after a rate limit
    await t.close()


def test_themes_find_words_in_russian_and_english():
    from app.services import themes

    assert themes.related('кофе')[0] == 'coffee' and 'latte' in themes.related('кофе')[1]
    assert themes.related('Кофейня')[0] == 'coffee'  # a form of the word still finds the theme
    assert themes.related('котики')[0] == 'cat'
    key, words = themes.related('space')
    assert key == 'space' and words[0] == 'space'
    key, words = themes.related('пельмени')  # no theme: the word itself, transliterated
    assert key is None and words[0] == 'pelmeni'
    assert themes.related('!!') == (None, [])
    for _, words in (themes.related(q) for q in ('крипта', 'music', 'аниме', 'qwerty')):
        assert all(w.isalpha() and w.islower() and w.isascii() for w in words)


def test_theme_generator_builds_names_from_the_words():
    from app.services import themes

    words = tuple(themes.related('кофе')[1])
    spec = Spec(length_min=5, length_max=8, mode='generator', pattern='theme', words=words)
    names = list(itertools.islice(candidates(7, spec), 60))
    assert len(names) == 60 and len(set(names)) == 60
    assert all(matches(n, spec) and 5 <= len(n) <= 8 for n in names)
    # most names visibly carry a piece of a theme word
    assert sum(any(w[:4] in n for w in words if len(w) >= 4) for n in names) >= 40
    assert names == list(itertools.islice(candidates(7, spec), 60))  # deterministic, so a job can resume
    assert spec_problem(Spec(length_min=5, length_max=8, mode='generator', pattern='theme')) == 'no words for this theme'


def test_learning_weights_follow_free_rates_and_keep_every_length():
    import itertools
    from collections import Counter

    from app.services import learning
    from app.services.generator import Spec, candidates

    rows = [('tak' + 'a' * 3, False)] * 300 + [('fre' + 'b' * 5, True)] * 200 + [('fre' + 'c' * 5, False)] * 100
    rows += [('kavomi', True)] * 50 + [('kavomi', False)] * 150 + [('xqzvtr', True)] * 20 + [('xqzvtr', False)] * 180
    data = learning.compute(rows)
    assert data['len_letters']['6'] == [70, 700] and data['len_letters']['8'] == [200, 300]
    b = learning.bias_for(data, {'length_min': 5, 'length_max': 8, 'chars': 'letters', 'category': 'regular'}, 'auto', None)
    w = dict(b['len'])
    assert w[8] > w[6] and all(v >= 0.25 / 4 for v in w.values())  # longer pays off, short ones still drawn
    assert abs(sum(w.values()) - 1) < 0.01
    arms = dict(b['arms'])  # Thompson sampling over strategies, each keeps an exploration floor
    assert set(arms) == {'pron', 'rand'} and abs(sum(arms.values()) - 1) < 0.01 and min(arms.values()) >= 0.2 / 2
    # nothing to learn from: no bias at all
    assert learning.bias_for(learning.compute([]), {'length_min': 5, 'length_max': 8}, 'auto', None) is None
    assert learning.bias_for(data, {'length_min': 5, 'length_max': 8}, 'generator', 'theme') is None
    assert learning.bias_for(data, {'length_min': 4, 'length_max': 6, 'category': 'collectible'}, 'auto', None) is None

    spec = Spec.from_filters({'length_min': 5, 'length_max': 8, 'bias': b}, 'auto', None)
    lens = Counter(len(u) for u in itertools.islice(candidates(5, spec), 2000))
    assert lens[8] > lens[6] and lens[5] > 0
