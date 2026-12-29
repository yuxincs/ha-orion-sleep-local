"""Dashboard card registration and release packaging."""

import json
import os
import shutil
from unittest.mock import AsyncMock, Mock
from zipfile import ZipFile

import pytest
from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import EVENT_COMPONENT_LOADED
from homeassistant.setup import async_setup_component

from custom_components.orion_sleep_local.const import DOMAIN
from scripts import package

CARD = "orion-sleep-card.js"
VERSION = json.loads((package.COMPONENT / "manifest.json").read_text())["version"]


@pytest.mark.parametrize("frontend_ready", [True, False])
async def test_card_registration(hass, frontend_ready):
    """A headless installation can start, and either setup order works."""
    register = AsyncMock()
    hass.http = Mock(async_register_static_paths=register)
    modules = frontend.UrlManager(Mock(), [])
    if frontend_ready:
        hass.data[frontend.DATA_EXTRA_MODULE_URL] = modules
        hass.config.components.add(frontend.DOMAIN)

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    if not frontend_ready:
        register.assert_not_awaited()
        hass.data[frontend.DATA_EXTRA_MODULE_URL] = modules
        hass.config.components.add(frontend.DOMAIN)
        hass.bus.async_fire(EVENT_COMPONENT_LOADED, {"component": frontend.DOMAIN})
        await hass.async_block_till_done()

    url = f"/{DOMAIN}/{CARD}"
    path = package.COMPONENT / "frontend" / CARD
    register.assert_awaited_once_with([StaticPathConfig(url, str(path))])
    assert modules.urls == {f"{url}?v={VERSION}"}


async def test_card_http_response(hass, hass_client_no_auth):
    """The module URL serves the bundled bytes as JavaScript on HA's HTTP app."""
    assert await async_setup_component(hass, "http", {})
    hass.config.components.add(frontend.DOMAIN)
    modules = frontend.UrlManager(Mock(), [])
    hass.data[frontend.DATA_EXTRA_MODULE_URL] = modules
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    (url,) = modules.urls
    client = await hass_client_no_auth()
    response = await client.get(url)
    assert response.status == 200
    assert response.content_type in {"application/javascript", "text/javascript"}
    path = package.COMPONENT / "frontend" / CARD
    assert await response.read() == await hass.async_add_executor_job(path.read_bytes)


@pytest.fixture
def release(tmp_path, monkeypatch):
    component = tmp_path / "custom_components" / DOMAIN
    shutil.copytree(package.COMPONENT, component)
    examples = tmp_path / "examples"
    examples.mkdir()
    for name in ("card.html", "curve.js"):
        shutil.copyfile(package.ROOT / "examples" / name, examples / name)
    monkeypatch.setattr(package, "ROOT", tmp_path)
    monkeypatch.setattr(package, "COMPONENT", component)
    return tmp_path / "dist"


def test_card_in_release(release):
    """The no-argument build includes installation files and a separate offline demo."""
    component = package.COMPONENT
    for name in ("frontend/preview.html", "brand/draft.png", "secrets.yaml"):
        (component / name).touch()
    package.main()

    card = component / "frontend" / CARD
    files = [
        *component.glob("*.py"),
        *component.glob("translations/*.json"),
        card,
        component / "brand/icon.png",
        component / "manifest.json",
        component / "icons.json",
        component / "services.yaml",
    ]
    with ZipFile(release / f"{DOMAIN}-{VERSION}.zip") as archive:
        assert archive.namelist() == sorted(
            path.relative_to(package.ROOT).as_posix() for path in files
        )
        for name in archive.namelist():
            assert archive.read(name) == (package.ROOT / name).read_bytes()

    html = (release / "orion-sleep-preview.html").read_text()
    assert "<script src=" not in html
    assert card.read_text() in html
    assert (package.ROOT / "examples/curve.js").read_text() in html


def test_reproducible_release(release):
    package.main()
    outputs = {path: path.read_bytes() for path in release.iterdir()}
    card = package.COMPONENT / "frontend" / CARD
    card.chmod(0o755)
    os.utime(card, (1_000_000_000, 1_000_000_000))
    package.main(tag=f"v{VERSION}")
    assert {path: path.read_bytes() for path in release.iterdir()} == outputs


@pytest.mark.parametrize(
    ("version", "tag"),
    [("1.2.3", "v1.2.4"), ("1.2.3", "1.2.3"), ("1.2.3-rc.1", "v1.2.3-rc.1")],
)
def test_reject_invalid_release_tag(release, version, tag):
    (package.COMPONENT / "manifest.json").write_text(json.dumps({"version": version}))
    with pytest.raises(SystemExit, match="Expected"):
        package.main(tag=tag)
    assert not release.exists()
