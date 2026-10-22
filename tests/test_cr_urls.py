"""common/cr_urls.py: classifying decrypted Crunchyroll request URLs."""
from __future__ import annotations

import cr_urls
from cr_urls import RequestKind


def test_series_page_happy_path():
    result = cr_urls.classify("https://www.crunchyroll.com/series/GYE5K0XVR/ace-attorney")
    assert result.kind is RequestKind.SERIES_PAGE
    assert result.ids == ("GYE5K0XVR",)


def test_series_page_bare_id_no_slug():
    result = cr_urls.classify("https://www.crunchyroll.com/series/gye5k0xvr")
    assert result.kind is RequestKind.SERIES_PAGE
    assert result.ids == ("GYE5K0XVR",)  # normalized to uppercase


def test_series_page_with_query_and_fragment():
    result = cr_urls.classify("https://www.crunchyroll.com/series/GYE5K0XVR?foo=bar#top")
    assert result.kind is RequestKind.SERIES_PAGE
    assert result.ids == ("GYE5K0XVR",)


def test_watch_page_happy_path():
    result = cr_urls.classify("https://www.crunchyroll.com/watch/G6NQ5DWX6/episode-1")
    assert result.kind is RequestKind.WATCH_PAGE
    assert result.ids == ("G6NQ5DWX6",)


def test_playback_via_main_domain():
    result = cr_urls.classify("https://www.crunchyroll.com/playback/v2/G6NQ5DWX6/session")
    assert result.kind is RequestKind.PLAYBACK
    assert result.ids == ("G6NQ5DWX6",)


def test_playback_via_manifest_prefix():
    result = cr_urls.classify("https://www.crunchyroll.com/playback/v2/manifest/G6NQ5DWX6")
    assert result.kind is RequestKind.PLAYBACK
    assert result.ids == ("G6NQ5DWX6",)


def test_up_next_happy_path():
    """classify() reports the raw id from the URL as UP_NEXT -- it's
    actually an episode/media id, not a series id, though that no longer
    matters for authorization: authz_helper.py treats UP_NEXT as
    browsing/discovery and allows it unconditionally (see that module's
    own handling), the id here is purely informational."""
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/discover/up_next/GYEXQKJG6")
    assert result.kind is RequestKind.UP_NEXT
    assert result.ids == ("GYEXQKJG6",)


def test_up_next_normalizes_id_to_uppercase_and_strips_query():
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/discover/up_next/gyexqkjg6?locale=en-US")
    assert result.kind is RequestKind.UP_NEXT
    assert result.ids == ("GYEXQKJG6",)


def test_blocked_shape_for_malformed_up_next_url():
    """Contains the guarded '/discover/up_next/' marker but no id follows
    -- must fail closed as BLOCKED_SHAPE, not fall through to OTHER (and
    from there to whatever the domain's own path allowlist permits under
    the broader /content/v.../discover/ prefix)."""
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/discover/up_next/")
    assert result.kind is RequestKind.BLOCKED_SHAPE


def test_cms_objects_single_id():
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/cms/objects/GYE5K0XVR")
    assert result.kind is RequestKind.CMS_OBJECTS
    assert result.ids == ("GYE5K0XVR",)


def test_cms_objects_multiple_ids():
    result = cr_urls.classify(
        "https://www.crunchyroll.com/content/v2/cms/objects/AAA111,BBB222?locale=en-US"
    )
    assert result.kind is RequestKind.CMS_OBJECTS
    assert result.ids == ("AAA111", "BBB222")


def test_cms_series_single_id():
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/cms/series/GYEXQKJG6?locale=en-US")
    assert result.kind is RequestKind.CMS_OBJECTS
    assert result.ids == ("GYEXQKJG6",)


def test_cms_series_seasons_suffix():
    result = cr_urls.classify(
        "https://www.crunchyroll.com/content/v2/cms/series/GYEXQKJG6/seasons?locale=en-US"
    )
    assert result.kind is RequestKind.CMS_OBJECTS
    assert result.ids == ("GYEXQKJG6",)


def test_cms_series_normalizes_id_to_uppercase():
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/cms/series/gyexqkjg6")
    assert result.kind is RequestKind.CMS_OBJECTS
    assert result.ids == ("GYEXQKJG6",)


def test_blocked_shape_for_malformed_cms_series_url():
    """Contains the guarded '/cms/series/' marker but no id follows --
    must fail closed as BLOCKED_SHAPE, not fall through to OTHER."""
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/cms/series/")
    assert result.kind is RequestKind.BLOCKED_SHAPE


def test_cms_season_episodes_single_id():
    result = cr_urls.classify(
        "https://www.crunchyroll.com/content/v2/cms/seasons/GYX0C4DGQ/episodes?locale=en-US"
    )
    assert result.kind is RequestKind.CMS_OBJECTS
    assert result.ids == ("GYX0C4DGQ",)


def test_cms_season_episodes_normalizes_id_to_uppercase():
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/cms/seasons/gyx0c4dgq/episodes")
    assert result.kind is RequestKind.CMS_OBJECTS
    assert result.ids == ("GYX0C4DGQ",)


def test_blocked_shape_for_malformed_cms_season_episodes_url():
    """Contains the guarded '/cms/seasons/' marker but doesn't match the
    '.../episodes' shape -- must fail closed as BLOCKED_SHAPE, not fall
    through to OTHER."""
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/cms/seasons/GYX0C4DGQ")
    assert result.kind is RequestKind.BLOCKED_SHAPE


def test_blocked_shape_for_malformed_watch_url():
    """Contains the guarded '/watch/' marker but the id has an invalid
    character, so it doesn't fullmatch WATCH_URL_RE -- must fail closed as
    BLOCKED_SHAPE, not fall through as a plain OTHER page."""
    result = cr_urls.classify("https://www.crunchyroll.com/watch/abc-def!/extra")
    assert result.kind is RequestKind.BLOCKED_SHAPE


def test_blocked_shape_for_malformed_playback_url():
    """Contains the guarded '/playback/' marker but no id follows -- must
    fail closed as BLOCKED_SHAPE, not fall through as a plain OTHER page."""
    result = cr_urls.classify("https://www.crunchyroll.com/playback/v2/")
    assert result.kind is RequestKind.BLOCKED_SHAPE


def test_blocked_shape_for_cms_objects_with_no_ids():
    result = cr_urls.classify("https://www.crunchyroll.com/content/v2/cms/objects/,,")
    assert result.kind is RequestKind.BLOCKED_SHAPE


def test_blocked_shape_for_non_string_or_empty_input():
    assert cr_urls.classify("").kind is RequestKind.BLOCKED_SHAPE
    assert cr_urls.classify(None).kind is RequestKind.BLOCKED_SHAPE  # type: ignore[arg-type]


def test_other_for_plain_page():
    result = cr_urls.classify("https://www.crunchyroll.com/")
    assert result.kind is RequestKind.OTHER


def test_other_for_unrelated_path():
    result = cr_urls.classify("https://www.crunchyroll.com/news/some-article")
    assert result.kind is RequestKind.OTHER


def test_percent_encoded_guarded_routes_are_classified_like_the_plain_ones():
    """internal #53: `%61` is "a". An encoded playback/watch URL used to match
    no shape and no guarded marker, fall to OTHER and be allowed by loose
    path rules (a trailing `?x=.json` satisfied the static-asset rule)."""
    playback = cr_urls.classify("https://www.crunchyroll.com/pl%61yback/v2/GUNAPPROVED/web/chrome/play?x=.json")
    assert playback.kind == RequestKind.PLAYBACK
    assert playback.ids == ("GUNAPPROVED",)
    watch = cr_urls.classify("https://www.crunchyroll.com/w%61tch/GUNAPPROVED?q=/v1/")
    assert watch.kind == RequestKind.WATCH_PAGE
    assert watch.ids == ("GUNAPPROVED",)


def test_dot_segments_are_blocked_not_attributed_to_the_first_id():
    """internal #53: `/playback/v2/<approved>/../<other>/...` resolves to
    <other> on the server but was classified as the approved id."""
    for url in (
        "https://www.crunchyroll.com/playback/v2/GAPPROVED/../GUNAPPROVED/web/chrome/play",
        "https://www.crunchyroll.com/watch/GAPPROVED/%2e%2e/GUNAPPROVED",
        "https://www.crunchyroll.com/watch/./GAPPROVED",
    ):
        assert cr_urls.classify(url).kind == RequestKind.BLOCKED_SHAPE, url


def test_doubled_slashes_are_collapsed_before_classifying():
    assert cr_urls.classify("https://www.crunchyroll.com//watch//GUNAPPROVED").kind == RequestKind.WATCH_PAGE
