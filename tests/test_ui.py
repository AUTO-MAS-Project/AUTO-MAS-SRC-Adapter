"""Verify the SRC blocks, native Vue Stage panel, and wheel packaging."""

import json
import subprocess
from pathlib import Path
from shutil import copy2, copytree
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import src_adapter
from app.api import plugin_router
from app.api._config_editors import config_editor_context, config_update_data
from app.config import ConfigCollection, config_manager
from app.core import Config, Plugin
from app.core.i18n import I18nManager
from app.models.config import PluginRecord, PluginRegistryCollection
from app.models.schema import DeclarativeBlockOut, HostBlockOut, PluginBlockOut
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.types import PluginState
from src_adapter.config import SrcConfig, SrcUserConfig
from src_adapter.plugin import Plugin as Adapter

NAME = "src_adapter"
SOURCE = Path(__file__).resolve().parents[1]
PACKAGE = Path(src_adapter.__file__).resolve().parent
UI = PACKAGE / "ui"
LOCALES = ("zh-CN", "en-US", "ja-JP")


async def test_stage_fields_and_translations_match_editable_hints():
    hints = SrcUserConfig()._get_ui_hints()["Stage"]
    expected = {f"Stage.{hint['field']}": hint for hint in hints if hint["editable"]}
    assert len(expected) == 9
    stage_js = (UI / "stage.js").read_text(encoding="utf-8")

    config_keys = {"Stage.FuelReserve.tip"}
    for key, hint in expected.items():
        field = hint["field"]
        assert field in stage_js, key
        config_keys.add(f"{key}.label")
        for option in hint.get("options", []):
            assert option["value"] in stage_js, f"{key}:{option['value']}"
            config_keys.add(f"{key}.options.{option['value']}")

    panel_keys = {
        f"panel.stage.{name}"
        for name in (
            "stageConfiguration",
            "activeStage",
            "materialCategory",
            "all",
            "calyxGolden",
            "calyxCrimson",
            "stagnantShadow",
            "disabled",
            "searchStages",
            "loading",
            "ready",
            "saving",
            "saved",
            "saveFailed",
            "locked",
        )
    }
    stage_prefixes = (
        "plugins.src_adapter.config.Stage.",
        "plugins.src_adapter.panel.stage.",
    )
    stage_keys = {f"plugins.src_adapter.config.{key}" for key in config_keys}
    stage_keys.update(f"plugins.src_adapter.{key}" for key in panel_keys)
    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({"src_adapter": PACKAGE})
    for locale in LOCALES:
        catalog_path = PACKAGE / "i18n" / f"{locale}.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        assert {
            key for key in catalog if key.startswith(stage_prefixes)
        } == stage_keys, locale
        messages, _ = await manager.get_messages(locale)
        assert (
            messages["plugins"]["src_adapter"]["config"]["Stage"]["FuelReserve"]["tip"]
            == (catalog["plugins.src_adapter.config.Stage.FuelReserve.tip"])
        )


async def test_account_tooltip_translations():
    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({"src_adapter": PACKAGE})
    for locale in LOCALES:
        messages, _ = await manager.get_messages(locale)
        tooltip = messages["plugins"]["src_adapter"]["panel"]["basicInfo"]
        assert set(tooltip) == {
            "accountSwitch",
            "cnPhone",
            "bilibiliAccount",
            "passwordTip",
        }
        assert all(tooltip.values()), locale


def test_panel_javascript():
    for path in sorted(UI.glob("*.js")):
        subprocess.run(["node", "--check", str(path)], check=True)


@pytest.mark.asyncio
async def test_config_blocks_and_stage_assets(monkeypatch):
    scripts = ConfigCollection.build([SrcConfig])
    await scripts.activate()
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    monkeypatch.setitem(config_manager._collections, "ScriptConfig", scripts)
    registry = PluginRegistryCollection.build()
    await registry.activate()
    record_uid = registry.add(
        PluginRecord,
        payload={"info": {"plugin_name": NAME, "state": PluginState.ENABLED}},
    )
    await registry.commit()
    monkeypatch.setattr(Config, "plugin_registry", registry)
    record = registry[record_uid]
    record._plugin_cls = Adapter
    monkeypatch.setattr(Plugin, "script_types", {record.uid: Adapter.decl})
    gate = CallGate()
    monkeypatch.setitem(Plugin._calls, record.uid, gate)
    frontend = MountedFrontend.load(
        PACKAGE, NAME, "SRC", None, gate, block_pages={"basic-info", "stage"}
    )
    assert frontend is not None
    assert frontend.diagnostics == []
    assert frontend.bindings == []
    assert frontend.block_pages == frozenset({"basic-info", "stage"})

    page_info = frontend.pages["stage"]["web"]
    assert page_info.panelApi == 2
    assert page_info.entry == "stage.js"
    assert page_info.styles == ["stage.css"]

    monkeypatch.setattr(Plugin, "http", HttpRegistry())
    mount = Plugin.http.mount(NAME, [], frontend=frontend)
    app = FastAPI()
    app.include_router(plugin_router)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        assets = f"{mount.prefix}/ui/{frontend.revision}"
        for page in ("basic-info", "stage"):
            js_resp = await client.get(f"{assets}/{page}.js")
            assert js_resp.status_code == 200
            assert js_resp.headers["Content-Type"].startswith("text/javascript")
            assert "__AUTO_MAS_PLUGIN_MODULE__" in js_resp.text
            assert "__AUTO_MAS_HOST__" in js_resp.text

            css_resp = await client.get(f"{assets}/{page}.css")
            assert css_resp.status_code == 200
            assert css_resp.headers["Content-Type"].startswith("text/css")

        for removed in ("stage.html", "i18n.js", "panel-sdk.js", "script.css"):
            assert (await client.get(f"{assets}/{removed}")).status_code == 404, removed

    await Adapter().pre_enable()
    script_uid, script = await Config.add_script("SRC")
    script_id = str(script_uid)
    assert config_editor_context(script).blocks == [
        DeclarativeBlockOut(groups=["Info"]),
        HostBlockOut(name="game_binding"),
        DeclarativeBlockOut(groups=["Run", "Update"]),
    ]

    user_uid, user = await Config.add_user(script_id)
    user_id = str(user_uid)
    password = {"Info": {"Password": "fixture-password"}}
    assert config_update_data(user, password, extra="forbid") == password
    await Config.update_user(script_id, user_id, password)
    assert user.Info.Password == password["Info"]["Password"]

    ui = config_editor_context(user)
    assert ui.blocks == [
        HostBlockOut(name="config_restore"),
        DeclarativeBlockOut(groups=["action"]),
        PluginBlockOut(
            pageId="basic-info",
            fallbackGroups=["Info"],
            mount=frontend.surface_mount(name=NAME, page="basic-info"),
        ),
        PluginBlockOut(
            pageId="stage",
            fallbackGroups=["Stage"],
            mount=frontend.surface_mount(name=NAME, page="stage"),
        ),
        DeclarativeBlockOut(groups=["Notify"]),
        HostBlockOut(name="webhooks"),
    ]
    assert [(pool.key, pool.kind) for pool in ui.backupTargets] == [
        ("mas", "user"),
        ("native", "script"),
    ]
    assert any(
        hint["field"] == "edit_native" and hint["editable"]
        for hint in user._get_ui_hints()["action"]
    )
    password_hint = next(
        hint for hint in user._get_ui_hints()["Info"] if hint["field"] == "Password"
    )
    assert password_hint["editable"] and password_hint["secret"]
    assert not password_hint["masked"]
    for pool in ui.backupTargets:
        backups = await Config.list_config_backups(script_id, user_id, pool.key)
        assert backups["items"] == []


def test_wheel_contains_ui_and_locales(monkeypatch):
    from setuptools.build_meta import build_wheel

    with TemporaryDirectory() as directory:
        root = Path(directory)
        sources = root / "sources"
        sources.mkdir()
        for filename in (
            "pyproject.toml",
            "README.md",
            "LICENSE",
            "MANIFEST.in",
            "CHANGELOG.md",
        ):
            copy2(SOURCE / filename, sources)
        copytree(SOURCE / "src" / NAME, sources / "src" / NAME)
        with monkeypatch.context() as patch:
            patch.chdir(sources)
            wheel = root / build_wheel(str(root))
        with ZipFile(wheel) as archive:
            names = set(archive.namelist())
            required = {
                f"{NAME}/ui/manifest.json",
                f"{NAME}/ui/basic-info.js",
                f"{NAME}/ui/basic-info.css",
                f"{NAME}/ui/stage.js",
                f"{NAME}/ui/stage.css",
                *(f"{NAME}/i18n/{locale}.json" for locale in LOCALES),
            }
            assert required <= names
            assert f"{NAME}/ui/stage.html" not in names
