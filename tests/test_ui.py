"""Verify the SRC blocks and the Stage card served by the host."""

import json
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from app.api import plugin_router
from app.api._config_editors import config_detail_ui, config_update_data
from app.config import ConfigCollection, config_manager
from app.core import Config, Plugin
from app.core.i18n import I18nManager
from app.models.config import PluginRecord, PluginRegistryCollection
from app.models.schema import DeclarativeBlockOut, HostBlockOut, PluginBlockOut
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.types import PluginState
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import src_adapter
from src_adapter.config import SrcConfig, SrcUserConfig
from src_adapter.plugin import Plugin as Adapter

PACKAGE = Path(src_adapter.__file__).resolve().parent
UI = PACKAGE / "ui"


class FormFields(HTMLParser):
    """Collect field keys and static choices inside their labelled rows."""

    def __init__(self):
        super().__init__()
        self.fields = {}
        self.translation_keys = set()
        self.row = None
        self.depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if translation_key := attrs.get("data-i18n"):
            self.translation_keys.add(translation_key)
        if key := attrs.get("data-field"):
            assert key not in self.fields
            self.fields[key] = []
            self.choices = self.fields[key]
            self.row = tag
        if self.row and tag == self.row:
            self.depth += 1
        if self.row and tag == "option":
            self.choices.append((attrs["value"], attrs["data-i18n"]))

    def handle_endtag(self, tag):
        if tag == self.row:
            self.depth -= 1
            if not self.depth:
                self.row = None


async def test_stage_fields_and_translations_match_editable_hints():
    hints = SrcUserConfig()._get_ui_hints()["Stage"]
    expected = {
        f"Stage.{hint['field']}": hint for hint in hints if hint["editable"]
    }
    form = FormFields()
    form.feed((UI / "stage.html").read_text(encoding="utf-8"))
    assert len(form.fields) == 9
    assert form.fields.keys() == expected.keys()
    config_keys = {"Stage.FuelReserve.tip"}
    for key, choices in form.fields.items():
        options = expected[key].get("options", [])
        assert sorted(choices) == sorted(
            (option["value"], f"{key}.options.{option['value']}") for option in options
        ), key
        config_keys.add(f"{key}.label")
        config_keys.update(message for _, message in choices)
    assert {
        key for key in form.translation_keys if key.startswith("Stage.")
    } == config_keys

    panel_keys = {key for key in form.translation_keys if key.startswith("panel.stage.")}
    panel_keys.update(
        f"panel.stage.{name}"
        for name in (
            "disabled", "searchStages", "loading", "ready", "saving", "saved", "saveFailed", "locked"
        )
    )
    catalog_keys = {f"plugins.src_adapter.config.{key}" for key in config_keys}
    catalog_keys.update(f"plugins.src_adapter.{key}" for key in panel_keys)
    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({"src_adapter": PACKAGE})
    for locale in ("zh-CN", "en-US", "ja-JP"):
        catalog_path = PACKAGE / "i18n" / f"{locale}.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        assert catalog.keys() == catalog_keys, locale
        messages, _ = await manager.get_messages(locale)
        assert messages["plugins"]["src_adapter"]["config"]["Stage"]["FuelReserve"]["tip"] == (
            catalog["plugins.src_adapter.config.Stage.FuelReserve.tip"]
        )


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
        payload={"info": {"plugin_name": "src_adapter", "state": PluginState.ENABLED}},
    )
    await registry.commit()
    monkeypatch.setattr(Config, "plugin_registry", registry)
    record = registry[record_uid]
    record._plugin_cls = Adapter
    monkeypatch.setattr(Plugin, "script_types", {record.uid: Adapter.decl})
    gate = CallGate()
    monkeypatch.setitem(Plugin._calls, record.uid, gate)
    frontend = MountedFrontend.load(
        PACKAGE, "src_adapter", "SRC", None, gate, block_pages={"stage"}
    )
    assert frontend is not None
    assert frontend.diagnostics == []
    assert frontend.bindings == []
    assert frontend.block_pages == frozenset({"stage"})
    monkeypatch.setattr(Plugin, "http", HttpRegistry())
    mount = Plugin.http.mount("src_adapter", [], frontend=frontend)
    app = FastAPI()
    app.include_router(plugin_router)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        assets = f"{mount.prefix}/ui/{frontend.revision}"
        for asset in (
            "stage.html",
            "stage.js",
            "stage.css",
            "_host/panel-sdk.js",
            "_host/panel-base.css",
        ):
            response = await client.get(f"{assets}/{asset}")
            assert response.status_code == 200, asset
        for removed in ("i18n.js", "panel-sdk.js", "script.css"):
            assert (await client.get(f"{assets}/{removed}")).status_code == 404, removed

    await Adapter().pre_enable()
    script_uid, script = await Config.add_script("SRC")
    script_id = str(script_uid)
    _, script_documents = await Config.get_script(script_id)
    assert config_detail_ui(script, script_documents).blocks == [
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

    _, documents = await Config.get_user(script_id, user_id)
    ui = config_detail_ui(user, documents)
    assert ui.blocks == [
        HostBlockOut(name="config_restore"),
        HostBlockOut(name="native_session"),
        DeclarativeBlockOut(groups=["Info"]),
        PluginBlockOut(
            pageId="stage",
            fallbackGroups=["Stage"],
            mount=frontend.surface_mount(name="src_adapter", page="stage"),
        ),
        DeclarativeBlockOut(groups=["Notify"]),
        HostBlockOut(name="webhooks"),
    ]
    assert [(pool.key, pool.kind) for pool in ui.backupTargets] == [
        ("mas", "user"),
        ("native", "script"),
    ]
    assert ui.nativeSession == "config"
    password_hint = next(hint for hint in ui.hints["Info"] if hint["field"] == "Password")
    assert password_hint["editable"] and password_hint["secret"]
    assert not password_hint["masked"]
    for pool in ui.backupTargets:
        backups = await Config.list_config_backups(script_id, user_id, pool.key)
        assert backups["items"] == []
