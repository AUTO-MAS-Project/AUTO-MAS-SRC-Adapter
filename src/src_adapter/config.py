"""SRC托管与账号配置，保留已有配置身份与字段。"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal
from uuid import UUID

from auto_mas_core import (
    AccountGameBinding,
    DeclarativeBlock,
    EmulatorEntry,
    GameBinding,
    HostBlock,
    Plugin,
    ScriptEntry,
    TagItem,
    UiVisibility,
    UserEntry,
    ui_visibility,
)
from auto_mas_core.host.config import (
    ConfigCollection,
    ConfigGroup,
    RefDeleteAction,
    Trigger,
    Virtual,
    collection,
    encrypted,
    legacy,
    ref,
    trigger,
    trigger_field,
    tz,
    ui,
    virtual_field,
)
from auto_mas_core.host.config_errors import ReportableError
from auto_mas_core.host.config_types import (
    FilePath,
    FolderPath,
    WindowsNameString,
)
from auto_mas_core.host.models_config_queue import Webhook
from auto_mas_core.host.models_config_shared import (
    none_as,
)
from auto_mas_core.host.utils import UTC4, is_remote_request, process_platform
from auto_mas_core.host.utils import constants as _utils_constants
from pydantic import Field, model_validator

from .constants import STARRAIL_STAGE_BOOK


# 专项自行生成账号标签，不依赖宿主私有展示函数。
def _tag_notes(config: Any) -> dict:
    """备注标签。"""
    notes = config.info.notes
    return {
        "text": (f"备注：{notes}" if len(notes) <= 20 else f"备注：{notes[:20]}..."),
        "color": "default",
    }


def _tag_proxy(config: Any, label: str = "日常", tz: tzinfo = UTC4) -> dict:
    """上次代理标签（默认使用东4区时间，tz 为游戏日时区），label 区分日常/任务文案。"""
    if (
        config.data.last_proxy_date.astimezone(tz).date() == datetime.now(tz=tz).date()
        and config.data.proxy_times > 0
    ):
        return {"text": f"{label}：已代理{config.data.proxy_times}次", "color": "green"}
    return {"text": f"{label}：未代理", "color": "orange"}


def _tag_remained_days(config: Any) -> dict:
    """剩余天数标签。"""
    remained_day = config.info.remained_day
    if remained_day == -1:
        tag_color = "default"
    elif remained_day == 0:
        tag_color = "red"
    elif remained_day <= 3:
        tag_color = "orange"
    elif remained_day <= 7:
        tag_color = "yellow"
    elif remained_day <= 30:
        tag_color = "blue"
    else:
        tag_color = "green"
    return {
        "text": (
            f"剩余天数：{remained_day}天" if remained_day >= 0 else "剩余天数：无期限"
        ),
        "color": tag_color,
    }


async def _clear_deleted_game(entry: ScriptEntry | UserEntry, _event: Any) -> None:
    await entry.update(
        type(entry).model_validate(
            {"game": {"game_id": "-", "device_id": "-", "unavailable_reason": ""}}
        ),
        check_visibility=False,
    )


class SrcGameBinding(GameBinding):
    game_id: Annotated[
        UUID | str,
        ref(
            "games",
            entry_types=(EmulatorEntry,),
            display_field="info.name",
            on_delete=RefDeleteAction.CUSTOM,
            on_delete_callback=_clear_deleted_game,
        ),
    ] = Field(default="-", description="模拟器；- 表示未选择")


class SrcUserConfig(UserEntry):
    """SRC 账号只使用托管的模拟器，不提供账号级绑定或订阅。"""

    game: Annotated[AccountGameBinding, ui(visibility=UiVisibility.HIDE)] = Field(
        default_factory=AccountGameBinding
    )

    @model_validator(mode="before")
    @classmethod
    def _prepare_input(cls, value):
        # 旧小写 info 是框架元数据，来源和覆写的实际值保存在大写 Info。
        if isinstance(value, dict) and any(key in value for key in ("Info", "Notify")):
            value = deepcopy(value)
            metadata = value.get("info")
            if isinstance(metadata, dict) and isinstance(value.get("Info"), dict):
                for old, current in (
                    ("Base", "mode"),
                    ("IfQuickConfig", "if_quick_config"),
                ):
                    if old in value["Info"]:
                        metadata.pop(current, None)
            # 旧基类附带的默认通知配置不参与专项通知，实际设置在旧专项分组中。
            if "Notify" in value:
                value.pop("notify", None)
        return super()._prepare_input(value)

    async def _activate_from_payload(self, payload, *, regenerate_uuids=False):
        await super()._activate_from_payload(
            type(self)._prepare_input(payload), regenerate_uuids=regenerate_uuids
        )

    class Action(ConfigGroup):
        open_config_folder: Annotated[Trigger, ui(action_ref="@config_source")] = (
            trigger(timeout=30, description="打开配置文件夹")
        )

    action: Action = Field(default_factory=Action, description="账号配置操作")

    @ui_visibility("action.open_config_folder")
    def _open_config_folder_visibility(self) -> UiVisibility:
        return (
            UiVisibility.SHOW
            if not is_remote_request() and self.info.config_path
            else UiVisibility.HIDE
        )

    @trigger_field("action.open_config_folder")
    async def open_config_folder(self) -> None:
        directory = self.info.config_path
        if not directory:
            raise ReportableError("账号尚未提供可用的配置目录")
        try:
            folder = Path(directory)
            # 空目录会被 SRC 恢复流程判为损坏的配置，首次保存前不要创建。
            if not folder.is_dir():
                raise ReportableError("SRC 配置目录尚未生成，请先保存脚本配置")
            await process_platform.platform_process.open_protocol(str(folder))
        except OSError as error:
            raise ReportableError("无法打开配置目录，请检查路径和访问权限") from error

    @ui_visibility("info.script_before_task")
    def _before_script_visibility(self) -> UiVisibility:
        return (
            UiVisibility.SHOW
            if self.info.if_script_before_task
            else UiVisibility.DISABLE
        )

    @ui_visibility("info.script_after_task")
    def _after_script_visibility(self) -> UiVisibility:
        return (
            UiVisibility.SHOW
            if self.info.if_script_after_task
            else UiVisibility.DISABLE
        )

    @ui_visibility("info.config_path")
    def _config_path_visibility(self) -> UiVisibility:
        """来源路径与运行元数据不作为专项账号的表单设置。"""
        return UiVisibility.HIDE

    @ui_visibility("info.proxy_status")
    def _proxy_status_visibility(self) -> UiVisibility:
        return UiVisibility.HIDE

    @ui_visibility("info.last_result")
    def _last_result_visibility(self) -> UiVisibility:
        return UiVisibility.HIDE

    @ui_visibility("info.plan_id")
    def _plan_id_visibility(self) -> UiVisibility:
        return UiVisibility.HIDE

    related_config: ClassVar = {}

    class DataFields(ConfigGroup):
        last_proxy_date: Annotated[
            datetime,
            tz(_utils_constants.UTC4),
            ui(format="date"),
            legacy(group="Data", name="LastProxyDate"),
        ] = Field(
            default_factory=lambda: datetime(2000, 1, 1, tzinfo=_utils_constants.UTC4),
            description="上次代理日期",
        )

        proxy_times: Annotated[
            int, Field(ge=0, le=9999), legacy(group="Data", name="ProxyTimes")
        ] = Field(default_factory=lambda: 0, description="代理次数")

    data: DataFields = Field(default_factory=DataFields)

    class InfoFields(UserEntry.Info):
        config_path: Virtual[str] = None

        mode: Annotated[
            Literal["shared", "independent", "native"],
            legacy(
                group="Info",
                name="Mode",
                convert=_utils_constants.normalize_base_source,
            ),
            legacy(group="Info", name="Base"),
        ] = Field(
            default_factory=lambda: "shared",
            description="base 来源（shared=共享/independent=独立/native=原生）",
        )

        id: Annotated[str, legacy(group="Info", name="Id")] = Field(
            default_factory=lambda: "", description="账号 ID"
        )

        if_quick_config: Annotated[bool, legacy(group="Info", name="IfQuickConfig")] = (
            Field(
                default_factory=lambda: True,
                description="是否启用覆写常规配置（与配置来源独立，按账号保存）",
            )
        )

        if_script_after_task: Annotated[
            bool, legacy(group="Info", name="IfScriptAfterTask")
        ] = Field(default_factory=lambda: False, description="任务后执行脚本")

        if_script_before_task: Annotated[
            bool, legacy(group="Info", name="IfScriptBeforeTask")
        ] = Field(default_factory=lambda: False, description="任务前执行脚本")

        name: Annotated[WindowsNameString, legacy(group="Info", name="Name")] = Field(
            default_factory=lambda: "新账号", description="账号名称"
        )

        notes: Annotated[
            str, ui(widget="textarea"), legacy(group="Info", name="Notes")
        ] = Field(default_factory=lambda: "无", description="备注")

        password: Annotated[str, encrypted(), legacy(group="Info", name="Password")] = (
            Field(default_factory=lambda: "", description="密码")
        )
        remained_day: Annotated[
            int,
            Field(ge=-1, le=9999),
            none_as(-1),
            legacy(group="Info", name="RemainedDay"),
        ] = Field(default_factory=lambda: -1, description="剩余天数")

        script_after_task: Annotated[
            FilePath, legacy(group="Info", name="ScriptAfterTask")
        ] = Field(description="任务后脚本路径", default_factory=lambda: None)

        script_before_task: Annotated[
            FilePath, legacy(group="Info", name="ScriptBeforeTask")
        ] = Field(description="任务前脚本路径", default_factory=lambda: None)

        server: Annotated[
            Literal[
                "CN-Official",
                "CN-Bilibili",
                "VN-Official",
                "OVERSEA-America",
                "OVERSEA-Asia",
                "OVERSEA-Europe",
                "OVERSEA-TWHKMO",
            ],
            legacy(group="Info", name="Server"),
        ] = Field(default_factory=lambda: "CN-Official", description="游戏服务器")

        enabled: Annotated[bool, legacy(group="Info", name="Status")] = Field(
            default_factory=lambda: True, description="是否启用"
        )

        tags: Annotated[Virtual[list[TagItem]], legacy(group="Info", name="Tag")] = (
            Field(default_factory=lambda: None, description="账号标签信息")
        )

    info: InfoFields = Field(default_factory=InfoFields)

    class NotifyFields(UserEntry.Notify):
        if_send_statistic: Annotated[
            bool,
            legacy(group="Notify", name="IfSendStatistic"),
            ui(visibility=lambda entry: entry._notify_visibility()),
        ] = Field(default=False, description="是否发送统计信息")

    notify: NotifyFields = Field(default_factory=NotifyFields)

    class StageFields(ConfigGroup):
        channel: Annotated[
            Literal["Relic", "Materials", "Ornament"],
            legacy(group="Stage", name="Channel"),
        ] = Field(default_factory=lambda: "Relic", description="关卡通道")

        echo_of_war: Annotated[
            Literal[
                "-",
                "Echo_of_War_The_Comedy_of_Doom",
                "Echo_of_War_Rusted_Crypt_of_the_Iron_Carcass",
                "Echo_of_War_Glance_of_Twilight",
                "Echo_of_War_Inner_Beast_Battlefield",
                "Echo_of_War_Salutations_of_Ashen_Dreams",
                "Echo_of_War_Borehole_Planet_Past_Nightmares",
                "Echo_of_War_Divine_Seed",
                "Echo_of_War_End_of_the_Eternal_Freeze",
                "Echo_of_War_Destruction_Beginning",
            ],
            legacy(group="Stage", name="EchoOfWar"),
        ] = Field(default_factory=lambda: "-", description="历战余响关卡")

        extract_reserved_trailblaze_power: Annotated[
            bool, legacy(group="Stage", name="ExtractReservedTrailblazePower")
        ] = Field(default_factory=lambda: False, description="使用储备开拓力")

        fuel_reserve: Annotated[
            int,
            Field(ge=0, le=9999),
            none_as(0),
            legacy(group="Stage", name="FuelReserve"),
        ] = Field(default_factory=lambda: 5, description="保留的燃料数量")

        materials: Annotated[
            Literal[
                "-",
                "Calyx_Golden_Memories_Planarcadia",
                "Calyx_Golden_Memories_Amphoreus",
                "Calyx_Golden_Memories_Penacony",
                "Calyx_Golden_Memories_The_Xianzhou_Luofu",
                "Calyx_Golden_Memories_Jarilo_VI",
                "Calyx_Golden_Aether_Planarcadia",
                "Calyx_Golden_Aether_Amphoreus",
                "Calyx_Golden_Aether_Penacony",
                "Calyx_Golden_Aether_The_Xianzhou_Luofu",
                "Calyx_Golden_Aether_Jarilo_VI",
                "Calyx_Golden_Treasures_Planarcadia",
                "Calyx_Golden_Treasures_Amphoreus",
                "Calyx_Golden_Treasures_Penacony",
                "Calyx_Golden_Treasures_The_Xianzhou_Luofu",
                "Calyx_Golden_Treasures_Jarilo_VI",
                "Calyx_Crimson_Destruction_Herta_StorageZone",
                "Calyx_Crimson_Destruction_Luofu_ScalegorgeWaterscape",
                "Calyx_Crimson_Destruction_Planarcadia_InkfordHermitage",
                "Calyx_Crimson_Preservation_Herta_SupplyZone",
                "Calyx_Crimson_Preservation_Penacony_ClockStudiosThemePark",
                "Calyx_Crimson_The_Hunt_Jarilo_OutlyingSnowPlains",
                "Calyx_Crimson_The_Hunt_Penacony_SoulGladScorchsandAuditionVenue",
                "Calyx_Crimson_The_Hunt_Amphoreus_MemortisShoreRuinsofTime",
                "Calyx_Crimson_Abundance_Jarilo_BackwaterPass",
                "Calyx_Crimson_Abundance_Luofu_FyxestrollGarden",
                "Calyx_Crimson_Erudition_Jarilo_RivetTown",
                "Calyx_Crimson_Erudition_Penacony_PenaconyGrandTheater",
                "Calyx_Crimson_Erudition_Planarcadia_SeafeldTVTower",
                "Calyx_Crimson_Harmony_Jarilo_RobotSettlement",
                "Calyx_Crimson_Harmony_Penacony_TheReverieDreamscape",
                "Calyx_Crimson_Nihility_Jarilo_GreatMine",
                "Calyx_Crimson_Nihility_Luofu_AlchemyCommission",
                "Calyx_Crimson_Nihility_Amphoreus_RadiantScarwoodGroveofEpiphany",
                "Calyx_Crimson_Remembrance_Amphoreus_StrifeRuinsCastrumKremnos",
                "Calyx_Crimson_Elation_Planarcadia_WorldEndTavern",
                "Stagnant_Shadow_Spike",
                "Stagnant_Shadow_Perdition",
                "Stagnant_Shadow_Duty",
                "Stagnant_Shadow_Deepsheaf",
                "Stagnant_Shadow_Blaze",
                "Stagnant_Shadow_Scorch",
                "Stagnant_Shadow_Roast",
                "Stagnant_Shadow_Ire",
                "Stagnant_Shadow_Ashes",
                "Stagnant_Shadow_Rime",
                "Stagnant_Shadow_Icicle",
                "Stagnant_Shadow_Nectar",
                "Stagnant_Shadow_Sirens",
                "Stagnant_Shadow_Fulmination",
                "Stagnant_Shadow_Doom",
                "Stagnant_Shadow_Mechwolf",
                "Stagnant_Shadow_Soundburst",
                "Stagnant_Shadow_Gust",
                "Stagnant_Shadow_Celestial",
                "Stagnant_Shadow_Gloam",
                "Stagnant_Shadow_Cinders",
                "Stagnant_Shadow_Quanta",
                "Stagnant_Shadow_Abomination",
                "Stagnant_Shadow_Gelidmoon",
                "Stagnant_Shadow_Devour",
                "Stagnant_Shadow_Mirage",
                "Stagnant_Shadow_Puppetry",
                "Stagnant_Shadow_Timbre",
                "Stagnant_Shadow_Sloggyre",
            ],
            legacy(group="Stage", name="Materials"),
        ] = Field(default_factory=lambda: "-", description="材料关卡")

        ornament: Annotated[
            Literal[
                "-",
                "Divergent_Universe_Bugs_Incoming",
                "Divergent_Universe_Gilded_Recollection",
                "Divergent_Universe_Within_the_West_Wind",
                "Divergent_Universe_Moonlit_Blood",
                "Divergent_Universe_Unceasing_Strife",
                "Divergent_Universe_Famished_Worker",
                "Divergent_Universe_Eternal_Comedy",
                "Divergent_Universe_To_Sweet_Dreams",
                "Divergent_Universe_Pouring_Blades",
                "Divergent_Universe_Fruit_of_Evil",
                "Divergent_Universe_Permafrost",
                "Divergent_Universe_Gentle_Words",
                "Divergent_Universe_Smelted_Heart",
                "Divergent_Universe_Untoppled_Walls",
            ],
            legacy(group="Stage", name="Ornament"),
        ] = Field(default_factory=lambda: "-", description="饰品关卡")

        relic: Annotated[
            Literal[
                "-",
                "Cavern_of_Corrosion_Path_of_the_Secret_Actor",
                "Cavern_of_Corrosion_Path_of_Insight",
                "Cavern_of_Corrosion_Path_of_Possession",
                "Cavern_of_Corrosion_Path_of_Hidden_Salvation",
                "Cavern_of_Corrosion_Path_of_Thundersurge",
                "Cavern_of_Corrosion_Path_of_Aria",
                "Cavern_of_Corrosion_Path_of_Uncertainty",
                "Cavern_of_Corrosion_Path_of_Cavalier",
                "Cavern_of_Corrosion_Path_of_Dreamdive",
                "Cavern_of_Corrosion_Path_of_Darkness",
                "Cavern_of_Corrosion_Path_of_Elixir_Seekers",
                "Cavern_of_Corrosion_Path_of_Conflagration",
                "Cavern_of_Corrosion_Path_of_Holy_Hymn",
                "Cavern_of_Corrosion_Path_of_Providence",
                "Cavern_of_Corrosion_Path_of_Drifting",
                "Cavern_of_Corrosion_Path_of_Jabbing_Punch",
                "Cavern_of_Corrosion_Path_of_Gelid_Wind",
            ],
            legacy(group="Stage", name="Relic"),
        ] = Field(default_factory=lambda: "-", description="遗器关卡")

        simulated_universe_world: Annotated[
            Literal[
                "-",
                "Simulated_Universe_World_3",
                "Simulated_Universe_World_4",
                "Simulated_Universe_World_5",
                "Simulated_Universe_World_6",
                "Simulated_Universe_World_8",
            ],
            legacy(group="Stage", name="SimulatedUniverseWorld"),
        ] = Field(default_factory=lambda: "-", description="模拟宇宙关卡")

        use_fuel: Annotated[bool, legacy(group="Stage", name="UseFuel")] = Field(
            default_factory=lambda: False, description="使用燃料"
        )

    stage: StageFields = Field(default_factory=StageFields)
    custom_webhooks: Annotated[
        ConfigCollection[Webhook], legacy(group="", name="Notify_CustomWebhooks")
    ] = collection(Webhook)

    def getTags(self) -> list[dict[str, str]]:
        """生成账号摘要标签。"""
        tags = []
        tags.append(_tag_proxy(self))
        tags.append(_tag_remained_days(self))
        if not self.info.if_quick_config:
            tags.append(_tag_notes(self))
            return tags

        tags.append(
            {
                "text": f"关卡：{STARRAIL_STAGE_BOOK.get(getattr(self.stage, self.stage.channel.lower()), '未知关卡')}",
                "color": "blue",
            }
        )
        tags.append(
            {
                "text": f"周本：{STARRAIL_STAGE_BOOK.get(self.stage.echo_of_war, '未知关卡')}",
                "color": "blue",
            }
        )
        tags.append(
            {
                "text": f"模拟宇宙：{STARRAIL_STAGE_BOOK.get(self.stage.simulated_universe_world, '未知关卡')}",
                "color": "blue",
            }
        )
        tags.append(_tag_notes(self))
        return tags

    @virtual_field("info.tags")
    def compute_tags(self) -> list[TagItem]:
        try:
            return [TagItem(**item) for item in self.getTags()]
        except Exception as exc:
            return [TagItem(text=str(exc), color="red")]

    @virtual_field("info.config_path")
    def plugin_config_path(self) -> str:
        """给账号编辑页提供当前来源对应的配置文件夹。"""
        from auto_mas_core import Config

        parent = self.parent
        script = parent.parent if parent is not None else None
        if not isinstance(script, SrcConfig):
            return ""
        if self.info.mode == "native":
            return str(script.info.path / "config") if script.info.path else ""
        owner = self.uid if self.info.mode == "independent" else "Default"
        return str(Config.data_path / str(script.uid) / str(owner) / "ConfigFile")


class SrcConfig(ScriptEntry):
    "SRC配置"

    game: SrcGameBinding = Field(
        default_factory=SrcGameBinding, description="游戏与设备"
    )

    ui_blocks = (
        DeclarativeBlock(("info",)),
        HostBlock("game_binding"),
        DeclarativeBlock(("run", "updates")),
    )

    class UpdateFields(ConfigGroup):
        takeover_enabled: Annotated[
            bool, legacy(group="Update", name="TakeoverEnabled")
        ] = Field(
            default=False,
            description="运行前由 MAS 预取 SRC 原生代码源并调用官方安装器完成更新，普通下载失败后沿用当前安装；运行期暂停原生更新并在任务结束后恢复",
        )

    updates: UpdateFields = Field(default_factory=UpdateFields)

    related_config: ClassVar = {}

    class InfoFields(ScriptEntry.Info):
        name: Annotated[str, legacy(group="Info", name="Name")] = Field(
            default_factory=lambda: "新 SRC 托管", description="SRC 托管名称"
        )

        path: Annotated[FolderPath, legacy(group="Info", name="Path")] = Field(
            default_factory=lambda: None, description="SRC 路径"
        )

    info: InfoFields = Field(default_factory=InfoFields)

    class RunFields(ConfigGroup):
        game_update_time_limit: Annotated[
            int,
            Field(ge=1, le=9999),
            none_as(1),
            legacy(group="Run", name="GameUpdateTimeLimit"),
        ] = Field(
            default_factory=lambda: 60,
            description="游戏更新时间限制（分钟）",
        )

        hard_time_limit: Annotated[
            int,
            Field(ge=1, le=9999),
            none_as(1),
            legacy(group="Run", name="HardTimeLimit"),
        ] = Field(
            default_factory=lambda: 120,
            description="单账号运行总时限（分钟），包含等待和全部重试",
        )

        if_auto_install_game_apk: Annotated[
            bool, legacy(group="Run", name="IfAutoInstallGameApk")
        ] = Field(
            default_factory=lambda: False,
            description="版本落后时是否由 MAS 自动下载并安装安装包",
        )

        if_check_game_update: Annotated[
            bool, legacy(group="Run", name="IfCheckGameUpdate")
        ] = Field(
            default_factory=lambda: False, description="是否在登录游戏前检查游戏更新"
        )

        proxy_times_limit: Annotated[
            int,
            Field(ge=0, le=9999),
            none_as(0),
            legacy(group="Run", name="ProxyTimesLimit"),
        ] = Field(default_factory=lambda: 0, description="代理次数限制")

        run_time_limit: Annotated[
            int,
            Field(ge=1, le=9999),
            none_as(1),
            legacy(group="Run", name="RunTimeLimit"),
        ] = Field(
            default_factory=lambda: 10,
            description="运行时间限制（分钟）",
        )

        run_times_limit: Annotated[
            int,
            Field(ge=1, le=9999),
            none_as(1),
            legacy(group="Run", name="RunTimesLimit"),
        ] = Field(default_factory=lambda: 3, description="运行次数限制")

        task_transition_method: Annotated[
            Literal["ExitGame", "ExitEmulator"],
            legacy(group="Run", name="TaskTransitionMethod"),
        ] = Field(default_factory=lambda: "ExitGame", description="任务切换方式")

        failure_replay_enabled: Annotated[bool, ui(span=8)] = Field(
            default=False, description="OBS 失败回放"
        )

    run: RunFields = Field(default_factory=RunFields)

    @ui_visibility("run.failure_replay_enabled")
    def _failure_replay_visibility(self) -> UiVisibility:
        return (
            UiVisibility.SHOW
            if Plugin.services.get("obs.save_replay") is not None
            else UiVisibility.HIDE
        )

    users: Annotated[
        ConfigCollection[SrcUserConfig], legacy(group="", name="UserData")
    ] = collection(SrcUserConfig)
