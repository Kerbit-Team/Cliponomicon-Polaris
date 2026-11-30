"""The backoffice brand (B-138): colour, theme switch, header with the grouped menu, logo and favicon, and the login."""

import pytest

from app.bootstrap.backoffice.mount import BRAND_STYLE, FAVICON_URL, LOGO_URL, add_brand
from tests.http.test_backoffice import backoffice  # noqa: F401 (fixture)


def _app_metadata(payload):
    for fragment in payload["fragments"]:
        metadata = fragment.get("component", {}).get("metadata", {})
        if metadata.get("type") == "App":
            return metadata
    raise AssertionError("no App in the answer")


@pytest.mark.http
def test_the_shell_carries_the_brand_and_the_header_layout(backoffice):  # noqa: F811
    shell = _app_metadata(backoffice.sync("", as_user="root").json())

    assert (shell["title"], shell["accentColor"], shell["themeToggle"]) == ("Cliponomicon Polaris", "#18181B", True)
    assert (shell["logo"], shell["favicon"], shell["style"]) == (LOGO_URL, FAVICON_URL, BRAND_STYLE)
    assert shell["variant"] == "HAMBURGER_MENU"


@pytest.mark.unit
def test_add_brand_fills_only_an_empty_logo_favicon_and_style():
    payload = {"a": [{"type": "App", "menu": [], "logo": None, "favicon": "/own.png"}], "b": {"type": "Form", "logo": None}}

    assert add_brand(payload) is True
    assert payload["a"][0] == {"type": "App", "menu": [], "logo": LOGO_URL, "favicon": "/own.png", "style": BRAND_STYLE}
    assert payload["b"]["logo"] is None  # not a shell
    assert add_brand(payload) is False


@pytest.mark.unit
def test_the_brand_colour_switches_with_the_theme():
    # Near black links would vanish on the dark background, so every colour has a light and a dark value.
    assert "--lumo-primary-color: light-dark(#18181B, #FAFAFA)" in BRAND_STYLE
    assert BRAND_STYLE.count("light-dark(") == 5


@pytest.mark.http
def test_the_brand_images_are_public_and_only_the_known_ones(client):
    image = client.get(LOGO_URL)
    assert (image.status_code, image.headers["content-type"]) == (200, "image/png")
    assert image.content.startswith(b"\x89PNG") and "max-age" in image.headers["cache-control"]
    assert client.get(FAVICON_URL).status_code == 200
    assert client.get("/backoffice/brand/..%2Fmount.py").status_code == 404
    assert client.get("/backoffice/brand/other.png").status_code == 404


@pytest.mark.http
def test_the_login_page_shows_the_logo_and_the_title(client):
    html = client.get("/backoffice/login").text

    assert f'<img src="{LOGO_URL}"' in html and f'href="{FAVICON_URL}"' in html
    assert "<h1>Cliponomicon Polaris</h1>" in html and "prefers-color-scheme: dark" in html
