"""Tests to make sure we can render static URLs appropriately"""

import pytest
from django.template.response import TemplateResponse
from django.test import Client
from django.urls import reverse
from pytest_django.asserts import assertInHTML


def test_home_url():
    url = reverse("home")

    assert url == "/"


def test_home_render(client: Client, static_files):
    """This mainly checks for things like base CSS/JS,
    which has bitten me in the past"""

    url = reverse("home")
    resp = client.get(url)
    assert isinstance(resp, TemplateResponse)
    assert resp.template_name == ["home.html"]


@pytest.mark.usefixtures("static_files")
@pytest.mark.django_db
@pytest.mark.parametrize(
    "url_name,expected",
    [
        ("home", ["Home"]),
        ("enrichment:index", ['<a href="/">Home</a>', "Enrichment"]),
        (
            "enrichment:assign-bulk",
            [
                '<a href="/">Home</a>',
                '<a href="/enrichment/">Enrichment</a>',
                "Bulk assign",
            ],
        ),
    ],
)
def test_breadcrumbs(client, superuser, url_name, expected):
    client.force_login(superuser)

    content = client.get(reverse(url_name)).content.decode()

    *links, current = expected
    items = [f"<li>{link}</li>" for link in links]
    items.append(f'<li aria-current="page">{current}</li>')
    assertInHTML(
        f'<nav aria-label="breadcrumb"><ol class="breadcrumb">{"".join(items)}</ol></nav>',
        content,
    )
