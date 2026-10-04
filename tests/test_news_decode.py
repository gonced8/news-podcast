from unittest.mock import patch

from news_podcast.news import decode_article_urls

GOOGLE_URL = "https://news.google.com/rss/articles/example?oc=5"


def test_googlenewsdecoder_imports_its_selectolax_backend():
    """Catch incompatible transitive selectolax releases during clean installs."""
    from googlenewsdecoder import gnewsdecoder

    # googlenewsdecoder 0.1.7 imports this legacy Modest-backed alias.
    from selectolax.parser import HTMLParser

    assert callable(gnewsdecoder)
    assert HTMLParser("<p>ok</p>").css_first("p").text() == "ok"


def test_decode_article_urls_accepts_0_1_7_response_format():
    articles = [{"title": "Example", "url": GOOGLE_URL, "category": "Principal"}]

    with patch(
        "googlenewsdecoder.gnewsdecoder",
        return_value={"status": True, "decoded_url": "https://publisher.example/article"},
    ) as decoder:
        result = decode_article_urls(articles, interval=0.5)

    assert result == [
        {
            "title": "Example",
            "url": "https://publisher.example/article",
            "category": "Principal",
        }
    ]
    decoder.assert_called_once_with(GOOGLE_URL, interval=0.5)


def test_decode_article_urls_keeps_google_url_when_0_1_7_reports_failure():
    articles = [{"title": "Example", "url": GOOGLE_URL, "category": "Principal"}]

    with patch(
        "googlenewsdecoder.gnewsdecoder",
        return_value={"status": False, "message": "Could not decode URL"},
    ):
        result = decode_article_urls(articles, interval=0)

    assert result == articles


def test_decode_article_urls_keeps_google_url_when_decoder_raises():
    articles = [{"title": "Example", "url": GOOGLE_URL, "category": "Principal"}]

    with patch("googlenewsdecoder.gnewsdecoder", side_effect=RuntimeError("network error")):
        result = decode_article_urls(articles, interval=0)

    assert result == articles
