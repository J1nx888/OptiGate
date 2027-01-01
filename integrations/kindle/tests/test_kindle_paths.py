"""What a request to Amazon's web reader is read as (paths.py; internal #612,
design "Reading the request", V1 and V2). The shapes are the recorded
ones (the internal planning notes), with public sample IDs."""
from __future__ import annotations

import itertools

import pytest

from og_integrations.kindle.paths import BookId, KindleRequest, RequestKind

A = "B0TESTBK0E"
B = "B0TESTBK1W"
Kind = RequestKind

RENDER = ("/renderer/render?version=3.0&asin={id}&contentType={type}&revision=1a2b&fontFamily=Bookerly&fontSize=8"
          "&dpi=160&height=900&width=1200&numPage=6&skipPageCount=0&startingPosition=12&packageType=TAR")

BOOK_REQUESTS = [
    ("GET", "/?asin={id}&ref_=kwl_kr_iv_rec_1", Kind.READER_PAGE),
    ("GET", RENDER.replace("{type}", "FullBook"), Kind.BOOK_CONTENT),
    ("GET", RENDER.replace("{type}", "Sample"), Kind.SAMPLE_CONTENT),
    ("GET", "/renderer/wordCount?asin={id}&revision=1a2b&contentType=FullBook&startPosition=1", Kind.BOOK_CONTENT),
    ("GET", "/service/mobile/reader/startReading?asin={id}&clientVersion=20000100", Kind.BOOK_CONTENT),
    ("GET", "/service/mobile/reader/getAnnotations?asin={id}&guid=x&clientVersion=20000100", Kind.BOOK_CONTENT),
    ("GET", "/service/mobile/reader/getSearchIndex?asin={id}&formatVersion=1", Kind.BOOK_CONTENT),
    ("GET", "/service/web/content/getSearchIndex?asin={id}&facet=x", Kind.BOOK_CONTENT),
    ("GET", "/sample/{id}?clientId=share&ref=x", Kind.SAMPLE_PAGE),
    ("GET", "/kindle-library/sample/{id}?ref_=x", Kind.SAMPLE_PAGE),
    ("GET", "/kindle-library/sample/{id}?ref_=x&asin={id}", Kind.SAMPLE_PAGE),
    ("GET", "/sample/meta/{id}?sampleAsin={id}&locale=en-US", Kind.SAMPLE_CONTENT),
    ("GET", "/sample/meta/with-fallback/{id}", Kind.SAMPLE_CONTENT),
    ("GET", "/sample/kcmsMetadata/{id}?revision=1&format=2", Kind.SAMPLE_CONTENT),
    ("GET", "/sample/rec/{id}?max=3&locale=en-US", Kind.SAMPLE_CONTENT),
    ("GET", "/sample/karamel-token?asin={id}", Kind.SAMPLE_CONTENT),
    ("POST", "/sample/reftag?ref_=x&asin={id}", Kind.SAMPLE_CONTENT),
]
OTHER_REQUESTS = [
    ("GET", "/"), ("GET", "/?ref_=x"), ("GET", "/landing"), ("GET", "/kindle-library"),
    ("GET", "/kindle-library/benefits"), ("GET", "/kindle-library/logout?ref_=x"),
    ("GET", "/kindle-library/mobile-not-available"), ("POST", "/kindle-library/metrics"),
    ("GET", "/reader/api/csrf/getToken"), ("GET", "/reader/api/art/registered-weblabs?packageName=x"),
    ("POST", "/reader/api/art/record-trigger"), ("POST", "/reader/uploadMetrics"),
    ("POST", "/reader/reader-session/still"),
    ("POST", "/reader/reader-session/can-start-reading"), ("POST", "/reader/reader-session/done"),
    ("POST", "/sample/trigger-weblab?weblab=x&expectedTreatment=T1"), ("GET", "/rd/uedata?x=1"),
    ("GET", "/favicon.ico"), ("GET", "/assets/images/0123456789abcdef.svg"),
    ("GET", "/kindle-library/search?query=x&libraryType=BOOKS&querySize=50"),
    ("GET", "/static/js/789-f0667c708c54acb5eaa8.chunk.js"),
]
REFUSED_THOUGH_KNOWN = [
    f"/kp/embed?asin={A}", f"/kp/card?asin={A}", f"/kp/kshare?asin={A}", "/kp/static/x.js", f"/manga/{A}",
    "/service-worker.js", "/notebook", f"/notebook?asin={A}", f"/litb/{A}", f"/sample/print/{A}",
    f"/service/web/content/startReading?asin={A}", f"/service/mobile/reader/startreading?asin={A}",
    f"/service/mobile/reader/startReading/?asin={A}", f"/service/mobile/reader/%73tartReading?asin={A}",
    f"/reader/reader-session/{A}",
    "/kindle-library/sample", "/kindle-library/sample/", f"/kindle-library/sample?asin={A}",
    f"/kindle-library/sample/{A}/", f"/kindle-library/sample/{A}/x", f"/kindle-library/Sample/{A}",
    f"/kindle-library/samples/{A}", f"/kindle-library/{A}", f"/kindle-library/sample//{A}",
    f"/kindle-library/sample/../sample/{A}", f"/kindle-library/sample/{A.lower()}", f"/kindle-library/sample/%42{A[1:]}",
    f"/kindle-library/sample/{A};x", f"/kindle-library/sample/{A}%2fx", f"/x/kindle-library/sample/{A}",
    f"/service/web/reader/startReading?asin={A}", "/kindle-library/search/", "/sample/", "/sample",
    "/assets/images/0a.svg/x", "/assets/images/0a.svgx", "/assets/images/0G.svg", "/assets/images/../x.svg",
    "/assets/images/0a.svg/../../renderer/render",
    "/static/js/1-0a.js", "/static/js/a-0a.chunk.js", "/static/js/1-0g.chunk.js", "/static/js/1-0a.chunk.jsx",
    "/static/js/1-0a.chunk.js/x", "/static/js/1-0a%2echunk.js", "/static/js/../1-0a.chunk.js", "/static/css/1-0a.chunk.js",
    "/static/js/1-0a.chunk.js%3f/../../sample/x", "/Static/js/1-0a.chunk.js", "/static/js/1-0a.chunk.js/../../renderer/render",
]
CONTENT = [(method, target) for method, target, _ in BOOK_REQUESTS]


def _kind(method, target):
    return KindleRequest.parse(method, target).kind


def _refused(method, target):
    """Refused whatever is approved: the parser gives it no books to decide on."""
    request = KindleRequest.parse(method, target)
    return request.kind in (Kind.BAD, Kind.UNKNOWN) and request.books == ()


# ---- the table ----

def test_the_librarys_sample_page_needs_no_query():
    request = KindleRequest.parse("GET", f"/kindle-library/sample/{A}")
    assert (request.kind, request.books) == (Kind.SAMPLE_PAGE, (A,))


@pytest.mark.parametrize("name", ["can-start-reading", "still", "done"])
def test_a_reading_session_is_only_ever_posted(name):
    assert _refused("GET", f"/reader/reader-session/{name}")
    assert _kind("POST", f"/reader/reader-session/{name}") is Kind.OTHER


@pytest.mark.parametrize("method,target,kind", BOOK_REQUESTS, ids=range(len(BOOK_REQUESTS)))
def test_a_request_about_a_book_names_it(method, target, kind):
    request = KindleRequest.parse(method, target.format(id=A))
    assert (request.kind, request.books) == (kind, (A,))


@pytest.mark.parametrize("method,target", OTHER_REQUESTS)
def test_a_request_about_no_book(method, target):
    assert KindleRequest.parse(method, target) == KindleRequest(Kind.OTHER, (), target.split("?")[0])


@pytest.mark.parametrize("target", REFUSED_THOUGH_KNOWN)
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_known_paths_that_are_never_allowed(method, target):
    assert _kind(method, target) is Kind.UNKNOWN


@pytest.mark.parametrize("method,target", [*CONTENT, *OTHER_REQUESTS], ids=range(len(CONTENT) + len(OTHER_REQUESTS)))
def test_only_the_tables_own_method_is_known(method, target):
    for other in {"GET", "POST", "HEAD", "PUT", "DELETE", "OPTIONS", "PATCH", "CONNECT", "get", "-", ""} - {method}:
        assert _kind(other, target.format(id=A)) is Kind.UNKNOWN, other


def test_every_book_in_the_path_and_the_query_is_found():
    assert KindleRequest.parse("GET", f"/sample/{A}?asin={B}").books == (A, B)
    assert KindleRequest.parse("GET", f"/sample/meta/{A}?sampleAsin={B}").books == (A, B)
    assert KindleRequest.parse("GET", f"/renderer/render?asin={A}&sampleAsin={B}").books == (A, B)
    # Also where the table needs none.
    assert KindleRequest.parse("GET", f"/kindle-library?asin={B}").books == (B,)
    assert KindleRequest.parse("POST", f"/reader/reader-session/done?asin={B}").books == (B,)


def test_the_logged_path_never_has_the_query():
    assert KindleRequest.parse("GET", f"/?asin={A}&token=secret").path == "/"
    assert KindleRequest.parse("GET", "/x?token=secret").path == "/x"
    assert KindleRequest.parse("GET", f"/renderer/render?asin={A}&asin={B}&token=secret").path == "/renderer/render"
    assert KindleRequest.parse("GET", "/é?token=secret").path == "/é"
    assert len(KindleRequest.parse("GET", "/" + "x" * 500).path) == 120


@pytest.mark.parametrize("text", [None, "", "B0TESTBK0", "B0TESTBK0E1", "b0testbk0e", "B0TESTBK0\n", "B0TESTBK0E\n",
                                  "B0TESTBK0٣", "B0TESTBK0Ｅ", " B0TESTBK0E", "B0TESTBK0-"])
def test_what_is_not_a_book_id(text):
    assert BookId.is_id(text) is False


# ---- the forms Amazon was tried with (K10, K22) ----

@pytest.mark.parametrize("target", [
    "//renderer/render", "/renderer/render/", "/renderer/%72ender", "/./renderer/render", "/x/../renderer/render",
    "/sample/../renderer/render", "/x/%2e%2e/renderer/render", "/Renderer/Render", "/renderer/RENDER",
    "/renderer%2frender", "/renderer/%2572ender", "/renderer\\render", "/renderer/render;x=1", "/renderer/render%09",
    "/renderer/render.json", "https://read.amazon.com/renderer/render", "read.amazon.com/renderer/render",
    "", "renderer/render", "*", "/renderer/render\t", "/renderer/render ", "/renderer/render\x00", "/renderer/render\n",
    "/renderer/rеnder", "/renderer//render", "/renderer/./render", "/%2e/renderer/render", "\\renderer\\render",
    "/renderer/render#", "/renderer/render%3f", "/renderer/render%20", "/renderer/render%00", "/renderer／render",
])
def test_another_spelling_of_a_path_is_refused(target):
    assert _refused("GET", f"{target}?asin={A}&contentType=FullBook")


@pytest.mark.parametrize("query", [
    "", "x=1", "asin=", "asin", "=", f"ASIN={A}", f"Asin={A}", f"aSIN={A}", f"%61sin={A}", f"asi%6e={A}", f"asi%6E={A}",
    f"asin={A.lower()}", f"asin[]={A}", f"asin[0]={A}", f"asin%00={A}", f"+asin={A}", f"%20asin={A}", f"asin+={A}",
    f"asin={A}%20", f"asin={A}%00", f"asin={A}+", f"asin=+{A}", f"asin=%42{A[1:]}", f"asin={A}&asin={B}",
    f"asin={B}&asin={A}", f"asin={A}&asin={A}", f"asin=&asin={A}", f"asin={A},{B}", f"asin={A}&ASIN={B}",
    f"asin={A}&%61sin={B}", f"asin={A};asin={B}", f"asin={A};ASIN={B}", f"?asin={A}", f"?asin={B}&asin={A}",
    f"asin={A}?asin={B}", f"asin={A}#", f"asin={A}&x#&asin={B}", f"asin={A}&xasin={B}", f"asin={A}&asin2={B}",
    f"asin={A}&sampleAsin={B}&sampleAsin={A}", f"asin={A}&sampleasin={B}", f"asin={A}&sampleAsin=", f"sampleAsin={A}x",
    f"asin={A}&asin.x={B}", f"asin={A}&a[asin]={B}", f"asin={A}\\", f"asin={A}/../{B}", f"asin=/{A}", f"asin={A}=",
    f"asin=={A}", f"asin={A}&аsin={B}", f"asin={A}&x=\x01", f"asin={A}&x=a b",
    f"x#&asin={A}", f"asin={A}&x=#",
])
def test_an_unclear_book_is_refused(query):
    assert _kind("GET", f"/renderer/render?{query}") is Kind.BAD


@pytest.mark.parametrize("query", [f"asin={A}", f";asin={A}", f"x=1;asin={A}", f"&&asin={A}&", f"asin={A};x=1",
                                   f"x=%20&asin={A}", f"x=a%26b&asin={A}", f"asin={A}&x=?"])
def test_the_exact_forms_that_are_read(query):
    assert KindleRequest.parse("GET", f"/renderer/render?{query}").books == (A,)


@pytest.mark.parametrize("path", [f"/sample/{A.lower()}", f"/sample/{A}x", f"/sample/{A[:-1]}", f"/sample/%42{A[1:]}",
                                  f"/sample/{A}/", f"/sample//{A}", f"/Sample/{A}", f"/sample/{A};x", f"/sample/{A}/x",
                                  f"/sample/x/{A}", f"/sample/meta//{A}", f"/sample/meta/x/{A}", f"/sample/rec/{A}/{B}",
                                  f"/{A}", f"/sample/{A}.json", f"/sample/{A}%00", f"/sample/{A}\n"])
def test_another_spelling_of_a_sample_path_is_refused(path):
    assert _refused("GET", path)


# ---- V2: generated variants of every content request ----

def _path_variants(path):
    for i, char in enumerate(path):
        yield path[:i] + f"%{ord(char):02x}" + path[i + 1:]
        yield path[:i] + f"%{ord(char):02X}" + path[i + 1:]
        yield path[:i] + f"%25{ord(char):02x}" + path[i + 1:]
        if char.swapcase() != char:
            yield path[:i] + char.swapcase() + path[i + 1:]
        for insert in ("/", ";", "\\", "%00", "%2f", "\x00", "\t", " ", "\r", "\n", "./", "/./", "/../", "é", "​"):
            yield path[:i] + insert + path[i:]
    for end in ("/", "/.", "/..", ";", ";x=1", "%20", "%00", ".json", "\x00", "\n", "\\", "//", "%2f", "​"):
        yield path + end


@pytest.mark.parametrize("method,target", CONTENT, ids=range(len(CONTENT)))
def test_no_generated_spelling_of_a_content_path_is_read_as_one(method, target):
    path, _, query = target.format(id=A).partition("?")
    count = 0
    for variant in _path_variants(path):
        if variant == path:
            continue
        count += 1
        assert _refused(method, f"{variant}?{query}"), repr(variant)
    # "/" has few characters to vary; every other path has hundreds.
    assert count > (15 if path == "/" else 200)


@pytest.mark.parametrize("method,target", CONTENT, ids=range(len(CONTENT)))
def test_no_generated_spelling_of_the_query_hides_a_second_book(method, target):
    """Whatever is added to a readable request, it is refused or the added
    book is among those that must be approved."""
    path, _, query = target.format(id=A).partition("?")
    names = ["".join(chars) for chars in itertools.product("aA", "sS", "iI", "nN")]
    names += [f"asin{extra}" for extra in ("[]", "%00", "+", "%20", ".", "\x00")]
    names += [f"{extra}asin" for extra in ("+", "%20", "?", "%00", "x", "amp;", "sample", "sampleA"[:6])]
    names += ["asin".replace(char, f"%{ord(char):02x}") for char in "asin"] + ["sampleAsin", "sampleasin", "SampleAsin"]
    for name, separator, first in itertools.product(names, "&;", (True, False)):
        extra = f"{name}={B}"
        both = f"{extra}{separator}{query}" if first else f"{query}{separator}{extra}"
        request = KindleRequest.parse(method, f"{path}?{both}")
        assert request.kind is Kind.BAD or B in request.books, both
        if request.kind is Kind.BAD:
            assert request.books == ()
