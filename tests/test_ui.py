"""Verify the SRC user-page binding, editable fields, and wheel packaging."""

import json
import os
import re
import subprocess
from copy import deepcopy
from email.parser import BytesParser
from pathlib import Path
from shutil import copy2, copytree
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from app.api import plugin_router, scripts_router
from app.api._config_editors import config_editor_context, config_update_data
from app.config import ConfigCollection, config_manager
from app.config.errors import ConfigAggregateError
from app.core import Config, Plugin
from app.core.i18n import I18nManager
from app.models.config import (
    EmulatorEntry,
    GameEntry,
    PluginRecord,
    PluginRegistryCollection,
)
from app.models.schema import DeclarativeBlockOut, HostBlockOut
from app.plugin.calls import CallGate
from app.plugin.frontend import MountedFrontend
from app.plugin.http import HttpRegistry
from app.plugin.types import PluginState
from auto_mas_core.host.utils import io as config_io
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

import src_adapter
from src_adapter.config import SrcConfig, SrcUserConfig
from src_adapter.plugin import Plugin as Adapter

NAME = "src_adapter"
SOURCE = Path(__file__).resolve().parents[1]
PACKAGE = Path(src_adapter.__file__).resolve().parent
UI = PACKAGE / "ui"
LOCALES = ("zh-CN", "en-US", "ja-JP")


async def test_game_binding_accepts_only_emulators_and_clears_deleted_target(
    monkeypatch,
):
    games = ConfigCollection.build([GameEntry, EmulatorEntry])
    scripts = ConfigCollection.build([SrcConfig])
    monkeypatch.setitem(config_manager._collections, "games", games)
    monkeypatch.setattr(Config, "GameConfig", games)
    await games.activate()
    emulator_uid = games.add(EmulatorEntry)
    client_uid = games.add(GameEntry)
    await games.commit()
    await scripts.activate()
    script_uid = scripts.add(SrcConfig)
    await scripts.commit()
    script = scripts[script_uid]
    user_uid = script.users.add(SrcUserConfig)
    await script.users.commit()
    user = script.users[user_uid]
    hint = next(
        item for item in script._get_ui_hints()["game"] if item["field"] == "game_id"
    )
    values = {str(option["value"]) for option in hint["options"]}
    assert str(emulator_uid) in values
    assert str(client_uid) not in values
    assert "@parent" not in values
    with pytest.raises(ConfigAggregateError, match="类型不符合"):
        await script.update(SrcConfig.model_validate({"game": {"game_id": client_uid}}))
    await script.update(SrcConfig.model_validate({"game": {"game_id": emulator_uid}}))
    assert "game" not in user._get_ui_hints()
    # 旧账号已保存的继承标记不应重新暴露账号级选择。
    old_uid = script.users.add(SrcUserConfig, payload={"game": {"game_id": "@parent"}})
    await script.users.commit()
    assert "game" not in script.users[old_uid]._get_ui_hints()
    # 旧客户端可能连同名称回传账号绑定。公开接口只接收可写的字段。
    monkeypatch.setattr(Config, "ScriptConfig", scripts)
    app = FastAPI()
    app.include_router(scripts_router)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/scripts/user/update",
            json={
                "scriptId": str(script_uid),
                "userId": str(user_uid),
                "data": {
                    "info": {"name": "new"},
                    "game": {"game_id": str(emulator_uid)},
                },
            },
        )
    assert response.json()["code"] == 200, response.text
    assert user.info.name == "new"
    assert user.game.game_id == user.game.device_id == "-"
    games.remove(emulator_uid)
    await games.commit()
    assert script.game.game_id == script.game.device_id == "-"

    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({"src_adapter": PACKAGE})
    for locale in LOCALES:
        messages, _ = await manager.get_messages(locale)
        game = messages["plugins"]["src_adapter"]["config"]["game"]
        assert game["label"] and game["game_id"]["label"]
        assert game["device_id"]["label"] and game["device_id"]["placeholder"]


async def test_legacy_account_fields_persist_only_canonical_names(tmp_path):
    path = tmp_path / "account.yaml"
    original = {
        "info": {"mode": "脚本", "if_quick_config": True},
        "Info": {
            "Name": "旧账号",
            "Status": False,
            "Base": "independent",
            "IfQuickConfig": False,
            "Id": "fixture-id",
            "Password": "fixture-password",
            "Notes": "第一行\n第二行",
            "RemainedDay": 7,
        },
        "Data": {"ProxyTimes": 4},
        "notify": {"enabled": False},
        "Notify": {
            "Enabled": True,
            "IfSendMail": True,
            "ToAddress": "fixture@example.invalid",
        },
        "Stage": {"Channel": "Materials", "UseFuel": True, "FuelReserve": 3},
    }
    before = deepcopy(original)
    config_io.write_file(path, original)
    user = SrcUserConfig.build(file=path)
    await user.activate()
    await config_manager.flush()
    assert original == before
    assert (user.info.name, user.info.enabled, user.info.mode) == (
        "旧账号",
        False,
        "independent",
    )
    assert not user.info.if_quick_config
    assert (user.info.password, user.info.notes, user.data.proxy_times) == (
        "fixture-password",
        "第一行\n第二行",
        4,
    )
    assert (user.stage.channel, user.stage.use_fuel, user.stage.fuel_reserve) == (
        "Materials",
        True,
        3,
    )
    assert user.notify.enabled and user.notify.if_send_mail
    assert [(tag.text, tag.color) for tag in user.info.tags] == [
        ("日常：未代理", "orange"),
        ("剩余天数：7天", "yellow"),
        ("备注：第一行\n第二行", "default"),
    ]
    saved = config_io.read_dict_file(path)
    assert "Info" not in saved and "Data" not in saved and "Stage" not in saved
    assert saved["info"]["mode"] == "independent"
    config_manager.unregister_root(user)
    restored = SrcUserConfig.build(file=path)
    await restored.activate()
    assert (
        restored.notify.enabled
        and restored.notify.to_address == "fixture@example.invalid"
    )
    assert (restored.info.password, restored.info.notes, restored.info.mode) == (
        "fixture-password",
        "第一行\n第二行",
        "independent",
    )


async def test_stage_fields_and_translations_match_editable_hints():
    hints = SrcUserConfig()._get_ui_hints()["stage"]
    expected = {f"stage.{hint['field']}": hint for hint in hints if hint["editable"]}
    assert len(expected) == 9
    stage_js = (UI / "user.js").read_text(encoding="utf-8")

    config_keys = {"stage.fuel_reserve.tip"}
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
        "plugins.src_adapter.config.stage.",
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
            messages["plugins"]["src_adapter"]["config"]["stage"]["fuel_reserve"]["tip"]
            == (catalog["plugins.src_adapter.config.stage.fuel_reserve.tip"])
        )


async def test_account_tooltips_and_server_options():
    from src_adapter.constants import STARRAIL_PACKAGE_NAME

    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({"src_adapter": PACKAGE})
    for locale in LOCALES:
        messages, _ = await manager.get_messages(locale)
        info = messages["plugins"]["src_adapter"]["user"]["config"]["info"]
        assert len(info["id"]["tip"].splitlines()) >= 3, locale
        assert info["password"]["tip"], locale
        options = info["server"]["options"]
        assert options.keys() == STARRAIL_PACKAGE_NAME.keys()
        assert all(label.strip() and label != key for key, label in options.items())


def test_panel_javascript():
    for path in sorted(UI.glob("*.js")):
        subprocess.run(["node", "--check", str(path)], check=True)


@pytest.mark.asyncio
async def test_user_page_binding_and_assets(monkeypatch):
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
    frontend = MountedFrontend.load(PACKAGE, NAME, "SRC", None, gate)
    assert frontend is not None
    assert frontend.diagnostics == []
    assert [binding.model_dump(exclude_none=True) for binding in frontend.bindings] == [
        {"surface": "user", "page": "user", "scriptType": "SRC"}
    ]
    assert frontend.block_pages == frozenset()

    page_info = frontend.pages["user"]["web"]
    assert page_info.panelApi == 2
    assert page_info.entry == "user.js"
    assert page_info.styles == ["user.css"]

    monkeypatch.setattr(Plugin, "http", HttpRegistry())
    mount = Plugin.http.mount(NAME, [], frontend=frontend)
    app = FastAPI()
    app.include_router(plugin_router)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        assets = f"{mount.prefix}/ui/{frontend.revision}"
        for page in ("user",):
            js_resp = await client.get(f"{assets}/{page}.js")
            assert js_resp.status_code == 200
            assert js_resp.headers["Content-Type"].startswith("text/javascript")
            assert "__AUTO_MAS_PLUGIN_MODULE__" in js_resp.text
            assert "__AUTO_MAS_HOST__" in js_resp.text

            css_resp = await client.get(f"{assets}/{page}.css")
            assert css_resp.status_code == 200
            assert css_resp.headers["Content-Type"].startswith("text/css")

        for removed in (
            "basic-info.js",
            "basic-info.css",
            "stage.js",
            "stage.css",
            "stage.html",
            "i18n.js",
            "panel-sdk.js",
            "script.css",
        ):
            assert (await client.get(f"{assets}/{removed}")).status_code == 404, removed

    await Adapter().pre_enable()
    script_uid, script = await Config.add_script("SRC")
    script_id = str(script_uid)
    assert config_editor_context(script).blocks == [
        DeclarativeBlockOut(groups=["info"]),
        HostBlockOut(name="game_binding"),
        DeclarativeBlockOut(groups=["run", "updates"]),
    ]

    user_uid, user = await Config.add_user(script_id)
    user_id = str(user_uid)
    password = {"info": {"password": "fixture-password"}}
    assert config_update_data(user, password, extra="forbid") == password
    await Config.update_user(script_id, user_id, password)
    assert user.info.password == password["info"]["password"]

    ui = config_editor_context(user)
    assert ui.blocks is None
    assert ui.frontendSurfaces == {
        "user": frontend.surface_mount(name=NAME, page="user")
    }
    assert [(pool.key, pool.kind) for pool in ui.backupTargets] == [
        ("mas", "user"),
        ("native", "script"),
    ]
    assert user.info.supported_modes == script.info.supported_modes
    assert {"ScriptConfig", "ScriptView"} <= set(user.info.supported_modes)
    await Config.update_user(script_id, user_id, {"info": {"mode": "independent"}})
    (folder,) = user._get_ui_hints()["action"]
    assert folder["field"] == "open_config_folder"
    assert folder["action_ref"] == "@config_source" and folder["editable"]
    from unittest.mock import AsyncMock

    from app.utils.remote_origin import remote_request
    from auto_mas_core.host.utils import process_platform

    with remote_request():
        assert not user._get_ui_hints().get("action")
    opened = AsyncMock()
    monkeypatch.setattr(process_platform.platform_process, "open_protocol", opened)
    from auto_mas_core.host.config_errors import ReportableError

    directory = Config.data_path / script_id / user_id / "ConfigFile"
    with pytest.raises(ReportableError, match="请先保存脚本配置"):
        await user.open_config_folder()
    assert not directory.exists()
    opened.assert_not_awaited()
    directory.mkdir(parents=True)
    await user.open_config_folder()
    opened.assert_awaited_once_with(str(directory))
    password_hint = next(
        hint for hint in user._get_ui_hints()["info"] if hint["field"] == "password"
    )
    assert password_hint["editable"] and password_hint["secret"]
    assert not password_hint["masked"]
    for pool in ui.backupTargets:
        backups = await Config.list_config_backups(script_id, user_id, pool.key)
        assert backups["items"] == []


def _check_market_metadata(archive):
    [path] = [p for p in archive.namelist() if p.endswith(".dist-info/METADATA")]
    info = BytesParser().parsebytes(archive.read(path))
    for item in info.get_all("Project-URL", []):
        _, url = item.split(",", 1)
        parsed = urlsplit(url.strip())
        assert parsed.scheme in {"https", "http"} and parsed.netloc
    body = info.get_payload(decode=True).decode("utf-8")
    match = re.match(r"^\s*<!--\s*auto-mas:i18n\s+(.*?)\s*-->", body, re.DOTALL)
    assert match, "wheel 缺少插件市场多语言展示声明"
    display = json.loads(match[1])
    for locale in ("zh_CN", "en", "ja"):
        for field in ("display_name_i18n", "description_i18n"):
            value = display[field].get(locale)
            assert isinstance(value, str) and value.strip(), (field, locale)
        tags = display["tags_i18n"].get(locale)
        assert (
            isinstance(tags, list)
            and tags
            and all(isinstance(tag, str) and tag.strip() for tag in tags)
        ), locale


def test_wheel_contains_ui_and_locales(monkeypatch, tmp_path):
    if os.environ.get("GITHUB_ACTIONS") == "true":
        [wheel] = (SOURCE / "dist").glob("*.whl")
        assert not PACKAGE.is_relative_to(SOURCE / "src")
    else:
        from setuptools.build_meta import build_wheel

        root = tmp_path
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
        _check_market_metadata(archive)
        names = set(archive.namelist())
        required = {
            f"{NAME}/ui/manifest.json",
            f"{NAME}/ui/user.js",
            f"{NAME}/ui/user.css",
            *(f"{NAME}/i18n/{locale}.json" for locale in LOCALES),
        }
        assert required <= names
        assert f"{NAME}/ui/stage.html" not in names
        assert f"{NAME}/ui/basic-info.js" not in names
        assert f"{NAME}/ui/stage.js" not in names


async def test_plugin_owns_non_base_ui_semantics():
    user = SrcUserConfig.build()
    await user.activate()
    hints = {hint["field"]: hint for hint in user._get_ui_hints()["info"]}
    assert hints["notes"].get("widget") == "textarea"
    assert hints["password"]["secret"]
    assert hints["script_before_task"]["path_kind"] == "file"
    assert not hints["script_before_task"]["editable"]
    user.info.if_script_before_task = True
    await user.commit()
    hints = {hint["field"]: hint for hint in user._get_ui_hints()["info"]}
    assert hints["script_before_task"]["editable"]
    notify = {hint["field"]: hint for hint in user._get_ui_hints()["notify"]}
    assert "if_send_statistic" in notify
    assert ("if_send_six_star" in notify) is False
    assert notify["enabled"]["editable"]
    assert all(
        not hint["editable"] for field, hint in notify.items() if field != "enabled"
    )
    assert [
        notify[field]["span"]
        for field in ("if_send_mail", "to_address", "if_server_chan", "server_chan_key")
    ] == [6, 18, 6, 18]
    user.notify.enabled = True
    await user.commit()
    assert all(hint["editable"] for hint in user._get_ui_hints()["notify"])
    manager = I18nManager(Config.resource_path / "i18n")
    manager.set_package_roots({"src_adapter": PACKAGE})
    for locale in LOCALES:
        messages, _ = await manager.get_messages(locale)
        plugin = messages["plugins"]["src_adapter"]
        run = plugin["script"]["config"]["run"]
        assert run["proxy_times_limit"]["valueLabels"]["0"]
        assert run["proxy_times_limit"]["unit"]
        assert run["hard_time_limit"]["label"]
        assert plugin["user"]["config"]["notify"]["if_send_statistic"]["label"]
        info = plugin["user"]["config"]["info"]
        for field in ("id", "password", "notes", "server", "remained_day"):
            assert info[field]["label"]
