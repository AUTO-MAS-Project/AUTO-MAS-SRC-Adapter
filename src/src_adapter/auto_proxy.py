#   AUTO-MAS: A Multi-Script, Multi-Config Management and Automation Software
#   Copyright © 2024-2025 DLmaster361
#   Copyright © 2025-2026 AUTO-MAS Team
#   This file is part of AUTO-MAS.
#   AUTO-MAS is free software: you can redistribute it and/or modify
#   it under the terms of the GNU Affero General Public License as
#   published by the Free Software Foundation, either version 3 of
#   the License, or (at your option) any later version.
#   AUTO-MAS is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See
#   the GNU Affero General Public License for more details.
#   You should have received a copy of the GNU Affero General Public License
#   along with AUTO-MAS. If not, see <https://www.gnu.org/licenses/>.
#   Contact: DLmaster_361@163.com
import asyncio
import re
import time
import uuid
from contextlib import suppress
from datetime import datetime
from pathlib import Path

from auto_mas_core import AutoProxyWorker
from auto_mas_core.host import core
from auto_mas_core.host.core import Config, Notify, Publisher
from auto_mas_core.host.core_history import aggregate_data
from auto_mas_core.host.core_notify_task_content import (
    build_script_statistics_payload as build_script_statistics_payload,
)
from auto_mas_core.host.models_emulator import DeviceInfo, DeviceStatus
from auto_mas_core.host.models_notification import LocalNotice
from auto_mas_core.host.models_schema import (
    HistoryAggregationItem,
    HistoryWrite,
    WSTaskNoticeData,
)
from auto_mas_core.host.models_task import LogRecord
from auto_mas_core.host.services import execute_script_task
from auto_mas_core.host.task_emulator_core import close_emulator
from auto_mas_core.host.task_proxy_helpers import (
    CONFIG_BASE_INDEPENDENT,
    CONFIG_BASE_SHARED,
    resolve_config_base,
)
from auto_mas_core.host.utils import (
    UTC4,
    LogMonitor,
    ProcessManager,
    get_logger,
    strptime,
)
from auto_mas_core.host.utils import io as _utils_io

from .constants import STARRAIL_PACKAGE_NAME
from .history import FailureReplay, save_history
from .tools import (
    archive_mas_runtime_backup,
    ensure_game_updated,
    kill_src_processes,
    login,
    poor_yaml_read,
    poor_yaml_write,
    promote_src_config_update,
    read_overlay_values,
    read_src_webui_port,
    recover_src_user_config,
    save_src_user_config,
    stage_src_config_update,
    validate_src_installation,
    write_src_process_state,
)

logger = get_logger("SRC脚本自动代理")

_FINAL_NOTIFICATION_TIMEOUT_SECONDS = 30
_FINAL_REPORT_TIMEOUT_SECONDS = 5
_FINAL_CLEANUP_TIMEOUT_SECONDS = 30
_SRC_LOG_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{1,6} ")


def _has_structured_src_log(log_content: list[str], message: str) -> bool:
    return any(
        _SRC_LOG_TIMESTAMP_RE.match(line) and message in line for line in log_content
    )


class AutoProxyTask(AutoProxyWorker):
    """使用托管实例执行一次 SRC 账号代理。"""

    def __init__(self, expander, user, config, *, device=None):
        super().__init__(expander, user, config, device=device)
        self.script_config = expander.script_config
        self._replay = FailureReplay()
        self.src_installation_id = expander.src_installation_id
        self.cur_user_item = user
        self.cur_user_uid = uuid.UUID(user.info.user_id)
        self.cur_user_config = config
        self._user_scripts_started = False
        self._last_log_time = None
        self._last_progress = time.monotonic()
        self.check_result = "-"
        self.cur_user_log: LogRecord = LogRecord()
        self._process_cleanup_failure_reported = False
        self.src_webui_port: int | None = None
        self.process_cleanup_success = True
        self.prepared = False
        self._src_injected_config: dict | None = None
        self._src_injected_deploy: dict | None = None
        # 配置来源三态与独立的覆写常规配置开关：来源决定是否下发 MAS 托管配置，
        # 覆写常规配置决定是否把面板值写进 SRC 原生配置（两段互不替代）。
        self.config_base, self.native_base = resolve_config_base(
            self.cur_user_config, CONFIG_BASE_SHARED
        )

    async def _check_account(self) -> str:

        # 单独运行脚本是用户主动指定的一次性运行，不受单日代理次数上限约束
        if (
            self.task_info.is_queue_task
            and self.script_config.run.proxy_times_limit != 0
            and (
                self.cur_user_config.data.proxy_times
                >= self.script_config.run.proxy_times_limit
            )
        ):
            await self.cur_user_item.set_state(status="跳过")
            return "今日代理次数已达上限, 跳过该账号"

        if self.cur_user_config.info.mode == CONFIG_BASE_INDEPENDENT:
            config_path = (
                Path.cwd()
                / f"data/{self.script_info.script_id}/{self.cur_user_uid}/ConfigFile"
            )
            recover_src_user_config(config_path)
            if not config_path.exists():
                await self.cur_user_item.set_state(status="异常")
                return (
                    "未找到用户的 SRC 配置文件，请先在账号配置页完成 「SRC配置」 步骤"
                )
        return "Pass"

    async def _prepare_account(self):

        self.src_process_manager = ProcessManager()
        self.src_log_monitor = LogMonitor(
            (0, 23), "%Y-%m-%d %H:%M:%S.%f", self.check_log
        )
        self.wait_event = asyncio.Event()
        self.user_start_time = datetime.now()
        self.log_start_time = datetime.now().astimezone()

        src_root_path = self.script_config.info.path
        if src_root_path is None:
            raise ValueError("Path未配置，请检查路径设置")
        self.src_root_path = src_root_path
        self.src_exe_path = self.src_root_path / "src.exe"
        self.src_set_path = self.src_root_path / "config"
        self.src_log_path = self.src_root_path / "log/2000-01-01_src.txt"
        self.src_process_state_path = (
            Path.cwd() / f"data/{self.script_info.script_id}/Temp.process.json"
        )

        self.run_book = False
        self.prepared = True

    def _resolve_log_file_path(self) -> Path:
        return self.src_log_path

    async def main_logic(self):
        limit = self.script_config.run.hard_time_limit
        deadline = asyncio.timeout(limit * 60)
        try:
            async with deadline:
                await self._run_account()
        except TimeoutError as error:
            if not deadline.expired():
                raise
            message = f"运行超过 {limit} 分钟，已停止 SRC"
            await self.cur_user_log.set_state(status=message)
            await self.cur_user_log.append_content(message + "\n")
            await self.script_info.set_log(message)
            self.run_book = False
            raise RuntimeError(message) from error

    async def _run_account(self):
        """自动代理模式主逻辑"""

        # 初始化每日代理状态
        self.curdate = datetime.now(tz=UTC4).strftime("%Y-%m-%d")
        if (
            self.cur_user_config.data.last_proxy_date.strftime("%Y-%m-%d")
            != self.curdate
        ):
            self.cur_user_config.data.last_proxy_date = datetime.now(tz=UTC4)
            await self.cur_user_config.commit()
            self.cur_user_config.data.proxy_times = 0
            await self.cur_user_config.commit()

        self.check_result = await self._check_account()
        if self.check_result != "Pass":
            if self.cur_user_item.status == "异常":
                await Publisher.send(
                    id=self.task_info.task_id,
                    type="task.notice",
                    data=WSTaskNoticeData(
                        level="error",
                        message=f"账号 {self.cur_user_item.name} 检查未通过: {self.check_result}",
                    ),
                )
            return

        await self._prepare_account()
        # 任务前脚本每账号一次，先于全部重试；后置脚本由收尾阶段成对执行
        self._user_scripts_started = True
        if self.cur_user_config.info.if_script_before_task:
            await execute_script_task(
                self.cur_user_config.info.script_before_task, "脚本前任务"
            )

        logger.info(f"开始代理账号: {self.cur_user_uid}")
        await self.cur_user_item.set_state(status="运行")

        for i in range(self.script_config.run.run_times_limit):
            if self.run_book:
                break
            self._replay.started = False
            logger.info(
                f"账号 {self.cur_user_item.name} - 尝试次数: {i + 1}/{self.script_config.run.run_times_limit}"
            )
            self.log_start_time = datetime.now().astimezone()
            self.cur_user_log = LogRecord()
            self._last_attempt = i + 1 == self.script_config.run.run_times_limit
            self.cur_user_log = await self.cur_user_item.add_log_record(
                self.log_start_time, self.cur_user_log
            )

            await self.script_info.set_log("正在启动模拟器...")
            # 启动模拟器
            try:
                emulator_info = await self._open_emulator()
            except Exception as e:
                if not await self.handle_pre_src_error("模拟器启动失败", e):
                    return
                continue

            await self.script_info.set_log(
                "正在启动模拟器...\n模拟器启动成功\n正在登录「崩坏·星穹铁道」..."
            )

            # 需要用户手动更新游戏时重试无意义，直接结束本模式的重试
            if self.script_config.run.if_check_game_update and (
                not await self.handle_game_update(emulator_info)
            ):
                break

            if emulator_info.status != DeviceStatus.ONLINE:
                if not await self.handle_pre_src_error("模拟器未就绪"):
                    return
                continue
            if self.cur_user_config.info.id:
                manager = core.MaaFWManager
                logged_in = await login(
                    emulator_info=emulator_info,
                    package_name=STARRAIL_PACKAGE_NAME[
                        self.cur_user_config.info.server
                    ],
                    id=self.cur_user_config.info.id,
                    password=self.cur_user_config.info.password,
                    get_agree_bilibili=lambda: Config.setting.Function.IfAgreeBilibili,
                    get_adb_tasker=lambda device: manager.get_adb_tasker(
                        device, resource_bundle=Path(__file__).parent / "resources"
                    ),
                    do_job=manager.do_job,
                )
                if not logged_in:
                    if not await self.handle_pre_src_error("「崩坏·星穹铁道」登录失败"):
                        return
                    continue
                await self.script_info.set_log("已切换至指定账号，正在启动 SRC")
            else:
                await self.script_info.set_log("正在启动 SRC，由 SRC 登录当前账号")

            await self.set_src(emulator_info)
            self.src_webui_port = read_src_webui_port(self.src_set_path)
            validate_src_installation(
                self.src_root_path,
                self.src_installation_id,
            )
            write_src_process_state(
                self.src_process_state_path,
                script_id=self.script_info.script_id,
                src_root_path=self.src_root_path,
                webui_port=self.src_webui_port,
                installation_id=self.src_installation_id,
            )

            logger.info(f"运行脚本任务: {self.src_exe_path}")
            self.wait_event.clear()
            t = datetime.now()
            await self.src_process_manager.open_process(
                self.src_exe_path,
                null_stream_to_pipe=True,
            )
            self._replay.started = True

            # 静默模式隐藏 SRC 窗口
            if Config.setting.Function.IfSilence:
                deadline = time.monotonic() + 60
                while time.monotonic() < deadline:
                    if await self.src_process_manager.is_visible():
                        await self.src_process_manager.hide_window()
                        break
                    await asyncio.sleep(0.1)

            # 等待日志文件生成
            await self.script_info.set_log("正在等待 SRC 日志文件生成")
            if_get_file = False
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                for log_file in self.src_log_path.parent.glob("*_src.txt"):
                    if log_file.is_file():
                        with suppress(ValueError):
                            if strptime(log_file.name, "%Y-%m-%d_src.txt", t) >= t:
                                self.src_log_path = log_file
                                logger.success(
                                    f"成功定位到日志文件: {self.src_log_path}"
                                )
                                if_get_file = True
                                break
                else:
                    await asyncio.sleep(1)

                if if_get_file:
                    break
            else:
                if not await self.handle_pre_src_error("未找到日志文件"):
                    return
                continue

            await self.src_log_monitor.start_monitor_file(
                self._resolve_log_file_path, self.log_start_time
            )
            await self.wait_event.wait()
            await self.src_log_monitor.stop()

            if self.cur_user_log.status == "Success!":
                self.run_book = True
                logger.info(f"账号: {self.cur_user_uid} - SRC 脚本进程完成代理任务")
                await self.script_info.set_log(
                    "检测到 SRC 脚本进程完成代理任务\n正在等待相关程序结束"
                )

                # 中止相关程序
                cleanup_success = await kill_src_processes(
                    self.src_process_manager,
                    src_exe_path=self.src_exe_path,
                    src_root_path=self.src_root_path,
                    src_set_path=self.src_set_path,
                    webui_port=self.src_webui_port,
                    expected_installation_id=self.src_installation_id,
                )
                if not cleanup_success:
                    await self._handle_process_cleanup_failure()
                    return

            else:
                logger.warning(
                    f"账号: {self.cur_user_uid} - 代理任务异常: {self.cur_user_log.status}"
                )
                await self.script_info.set_log(
                    f"{self.cur_user_log.status}\n正在中止相关程序"
                )

                # 中止相关程序
                async with self._replay_before_stop(final=self._last_attempt):
                    cleanup_success = await self.kill_managed_process()
                if not cleanup_success:
                    await self._handle_process_cleanup_failure()

                try:
                    await Notify.send_notice(
                        LocalNotice(
                            title="账号自动代理出现异常！",
                            message=f"账号 {self.cur_user_item.name} 的自动代理出现一次异常",
                            ticker=f"{self.cur_user_item.name}的自动代理出现异常",
                            duration_seconds=3,
                        )
                    )
                except Exception:
                    pass
                if not cleanup_success:
                    return

            await asyncio.sleep(10)
            # 回写 MAS 基础配置
            if self.cur_user_config.info.mode == CONFIG_BASE_INDEPENDENT:
                save_src_user_config(
                    self.src_set_path,
                    Path.cwd()
                    / f"data/{self.script_info.script_id}/{self.cur_user_uid}/ConfigFile",
                    expected_installation_id=self.src_installation_id,
                    runtime_baseline=self._src_injected_config,
                    runtime_deploy_baseline=self._src_injected_deploy,
                )
                logger.success("SRC 脚本配置文件已更新")

    async def handle_pre_src_error(
        self, error_message: str, e: Exception | None = None
    ) -> bool:
        """记录启动前错误并清理关联进程。

        Args:
            error_message (str): 用户可见的错误信息。
            e (Exception | None): 原始异常。

        Returns:
            bool: SRC 相关进程均清理成功时返回 True。
        """

        if e is None:
            logger.warning(f"账号: {self.cur_user_uid} - {error_message}")
            await Publisher.send(
                id=self.task_info.task_id,
                type="task.notice",
                data=WSTaskNoticeData(level="error", message=error_message),
            )
        else:
            logger.opt(exception=True).warning(
                f"账号: {self.cur_user_uid} - {error_message}: {e}"
            )
            await Publisher.send(
                id=self.task_info.task_id,
                type="task.notice",
                data=WSTaskNoticeData(level="error", message=f"{error_message}: {e}"),
            )
        await self.cur_user_log.set_state(content=[f"{error_message}, 无日志记录"])
        await self.cur_user_log.set_state(status=error_message)

        async with self._replay_before_stop(final=self._last_attempt):
            cleanup_success = await self.kill_managed_process()
        if not cleanup_success:
            await self._handle_process_cleanup_failure()

        try:
            await Notify.send_notice(
                LocalNotice(
                    title="账号自动代理出现异常！",
                    message=f"账号 {self.cur_user_item.name} 自动代理时{error_message}",
                    ticker=f"{self.cur_user_item.name}的自动代理出现异常",
                    duration_seconds=3,
                )
            )
        except Exception:
            pass
        return cleanup_success

    async def handle_game_update(self, emulator_info: DeviceInfo) -> bool:
        """登录游戏前接管游戏更新。

        Returns:
            bool: 是否可以继续本次代理；``False`` 表示需要用户手动更新游戏。
        """

        await self.script_info.set_log("正在检查游戏更新")

        async def report(text: str) -> None:
            await self.script_info.set_log(text)

        try:
            result = await ensure_game_updated(
                adb_path=self.emulator.get_adb_path(),
                adb_address=emulator_info.adb_address,
                server=self.cur_user_config.info.server,
                package_name=STARRAIL_PACKAGE_NAME[self.cur_user_config.info.server],
                apk_dir=Path.cwd() / "data/GameApk",
                if_auto_install=self.script_config.run.if_auto_install_game_apk,
                time_limit=self.script_config.run.game_update_time_limit,
                progress=report,
            )
        except Exception as e:
            # 检查本身异常不应阻断代理，交回原有登录流程判定
            logger.opt(exception=True).warning(f"游戏更新检查异常: {e}")
            return True

        logger.info(f"游戏更新检查结果: {result.status} - {result.message}")

        if result.status != "NeedManualUpdate":
            return True

        await self.cur_user_log.set_state(content=[result.message])
        await self.cur_user_log.set_state(status="游戏需要手动更新")
        await self.script_info.set_log(result.message)

        await Publisher.send(
            id=self.task_info.task_id,
            type="task.notice",
            data=WSTaskNoticeData(level="error", message=result.message),
        )
        await self._close_emulator()

        await Notify.send_notice(
            LocalNotice(
                title="游戏需要手动更新！",
                message=result.message,
                ticker=f"{self.cur_user_item.name}的游戏需要手动更新",
                duration_seconds=3,
            )
        )
        return False

    async def _open_emulator(self) -> DeviceInfo:
        logger.info(f"启动模拟器: {self.device.device_uid}")
        self.expander.emulator_needs_close = True
        return await self.emulator.open(
            self.device.device_uid,
            STARRAIL_PACKAGE_NAME[self.cur_user_config.info.server],
        )

    async def _close_emulator(self) -> bool:
        if not self.expander.emulator_needs_close:
            return True
        if not await close_emulator(self, timeout=_FINAL_CLEANUP_TIMEOUT_SECONDS):
            return False
        self.expander.emulator_needs_close = False
        return True

    async def kill_managed_process(self) -> bool:
        """中止 SRC 和模拟器关联进程。

        Returns:
            bool: SRC 相关进程均清理成功时返回 True。
        """

        self.process_cleanup_success = False
        cleanup_success = await kill_src_processes(
            self.src_process_manager,
            src_exe_path=self.src_exe_path,
            src_root_path=self.src_root_path,
            src_set_path=self.src_set_path,
            webui_port=self.src_webui_port,
            listener_wait_timeout=2.0,
            expected_installation_id=self.src_installation_id,
        )
        logger.info("中止模拟器进程")
        await self._close_emulator()
        return cleanup_success

    async def set_src(self, emulator_info: DeviceInfo) -> None:
        """配置 SRC 脚本运行参数"""
        logger.info("开始配置 SRC 运行参数: 自动代理")

        # 配置前关闭可能未正常退出的脚本进程
        self.process_cleanup_success = False
        cleanup_success = await kill_src_processes(
            self.src_process_manager,
            src_exe_path=self.src_exe_path,
            src_root_path=self.src_root_path,
            src_set_path=self.src_set_path,
            webui_port=self.src_webui_port,
            expected_installation_id=self.src_installation_id,
        )
        if not cleanup_success:
            raise RuntimeError("未能完全中止 SRC 进程")
        validate_src_installation(
            self.src_root_path,
            self.src_installation_id,
        )

        # ── 第一段：来源落盘 ──────────────────────────────────────────
        # 用 MAS 托管配置作为本次运行的基底。原生来源不下发 overlay ——
        # 原生来源的事实源就是 SRC 安装目录里现有的原生配置。
        overlay_path = None
        if self.config_base == CONFIG_BASE_SHARED:
            overlay_path = (
                Path.cwd() / f"data/{self.script_info.script_id}/Default/ConfigFile"
            )
        elif self.config_base == CONFIG_BASE_INDEPENDENT:
            overlay_path = (
                Path.cwd()
                / f"data/{self.script_info.script_id}/{self.cur_user_uid}/ConfigFile"
            )
        elif self.native_base:
            native = Path.cwd() / f"data/{self.script_info.script_id}/Temp"
            if native.is_dir():
                overlay_path = native
        if overlay_path is not None:
            recover_src_user_config(overlay_path)
            # 下发前归档下发源到账号池（运行回写会覆盖它；带页面核心字段
            # 侧车，指纹去重，失败不阻断运行）。native 池由 manager.prepare
            # 在任务级一次性归档。原生来源无 MAS 配置目录：Temp 是安装 config/
            # 快照、不属于 mas 池内容，跳过归档——归进 mas 池会在切到independent 来源
            # 后恢复该备份时把安装快照写进自己的 ConfigFile（对齐
            # restore_service「原生来源 mas 池为空」语义）
            if not self.native_base:
                with suppress(Exception):
                    archive_mas_runtime_backup(
                        self.script_info.script_id,
                        str(self.cur_user_uid),
                        overlay_path,
                        overlay=read_overlay_values(self.cur_user_config),
                        # 备份标注来源：tri_state 池跨来源恢复靠它切回
                        base=self.config_base,
                    )

        staging_path = stage_src_config_update(
            self.src_set_path,
            expected_installation_id=self.src_installation_id,
            overlay_path=overlay_path,
        )

        src_set = _utils_io.read_file(staging_path / "src.json")
        deploy_set = poor_yaml_read(staging_path / "deploy.yaml")

        # 运行期更新覆盖与 Run 一同处于现有配置快照范围，最终恢复原生配置。
        self._src_injected_deploy = None
        if self.script_config.updates.takeover_enabled:
            self._src_injected_deploy = {
                key: False
                for key in ("AutoUpdate", "EnableReload", "AppAsarUpdate")
                if key in deploy_set
            }
            deploy_set.update(self._src_injected_deploy)

        # 直接运行任务
        deploy_set["Run"] = ["src"]

        # 模拟器基础配置
        if emulator_info.adb_address != "Unknown":
            src_set["Alas"]["Emulator"]["Serial"] = emulator_info.adb_address
        src_set["Alas"]["Emulator"]["GameClient"] = "android"
        src_set["Alas"]["Emulator"]["PackageName"] = self.cur_user_config.info.server
        src_set["Alas"]["Emulator"]["GameLanguage"] = "cn"
        src_set["Alas"]["Emulator"]["AdbRestart"] = True

        # 错误处理方式
        src_set["Alas"]["Error"]["Restart"] = "game"

        # 任务间切换方式
        src_set["Alas"]["Optimization"]["WhenTaskQueueEmpty"] = "close_game"

        if self.cur_user_config.info.if_quick_config:
            self._apply_src_quick_config(src_set)

        _utils_io.write_file(staging_path / "src.json", src_set)
        poor_yaml_write(
            deploy_set,
            staging_path / "deploy.yaml",
            (
                staging_path / "deploy.template-cn.yaml"
                if (staging_path / "deploy.template-cn.yaml").exists()
                else None
            ),
        )
        promote_src_config_update(
            self.src_set_path,
            staging_path,
            expected_installation_id=self.src_installation_id,
        )
        self._src_injected_config = (
            src_set if self.cur_user_config.info.if_quick_config else None
        )
        logger.info("脚本运行参数配置完成: 自动代理")

    def _apply_src_quick_config(self, src_set: dict) -> None:
        """关卡面板覆盖，不包含来源导入和运行所需设置。"""

        # 养成规划
        src_set["Dungeon"]["PlannerTarget"]["Enable"] = False

        # 后备开拓力与燃料
        trailblaze_power = {
            "ExtractReservedTrailblazePower": self.cur_user_config.stage.extract_reserved_trailblaze_power,
            "UseFuel": self.cur_user_config.stage.use_fuel,
            "FuelOnlyPlanner": False,
            "FuelReserve": self.cur_user_config.stage.fuel_reserve,
        }
        src_set["Dungeon"]["TrailblazePower"] = trailblaze_power
        src_set["Ornament"]["TrailblazePower"] = trailblaze_power

        # 每日副本关卡配置
        src_set["Dungeon"]["Scheduler"]["Enable"] = True
        main_stage = getattr(
            self.cur_user_config.stage,
            self.cur_user_config.stage.channel.lower().lower().lower().lower().lower(),
        )
        relic_stage = self.cur_user_config.stage.relic
        materials_stage = self.cur_user_config.stage.materials
        ornament_stage = self.cur_user_config.stage.ornament
        if (
            self.cur_user_config.stage.channel in ("Relic", "Materials")
            and main_stage != "-"
        ):
            src_set["Dungeon"]["Dungeon"]["Name"] = main_stage
        if (
            not str(self.cur_user_config.stage.materials).startswith("Stagnant_Shadow")
            and materials_stage != "-"
        ):
            src_set["Dungeon"]["Dungeon"]["NameAtDoubleCalyx"] = materials_stage
        if relic_stage != "-":
            src_set["Dungeon"]["Dungeon"]["NameAtDoubleRelic"] = relic_stage

        # 饰品提取关卡配置
        if self.cur_user_config.stage.channel == "Ornament":
            src_set["Ornament"]["Scheduler"]["Enable"] = True
            src_set["Ornament"]["Ornament"]["UseStamina"] = True
        else:
            src_set["Ornament"]["Ornament"]["UseStamina"] = False
        if ornament_stage != "-":
            src_set["Ornament"]["Ornament"]["Dungeon"] = ornament_stage

        # 历战余响关卡配置
        if self.cur_user_config.stage.echo_of_war == "-":
            src_set["Weekly"]["Scheduler"]["Enable"] = False
        else:
            src_set["Weekly"]["Scheduler"]["Enable"] = True
            src_set["Weekly"]["Weekly"]["Name"] = self.cur_user_config.stage.echo_of_war

        # 模拟宇宙关卡配置
        if self.cur_user_config.stage.simulated_universe_world == "-":
            src_set["Rogue"]["Scheduler"]["Enable"] = False
        else:
            src_set["Rogue"]["Scheduler"]["Enable"] = True
            src_set["Rogue"]["RogueWorld"]["World"] = (
                self.cur_user_config.stage.simulated_universe_world
            )

    async def check_log(self, log_content: list[str], latest_time: datetime) -> None:
        """日志回调"""

        if self._last_log_time != latest_time:
            self._last_log_time = latest_time
            self._last_progress = time.monotonic()
        log = "".join(log_content)
        await self.cur_user_log.set_state(content=log_content)
        await self.script_info.set_log(log)

        if _has_structured_src_log(log_content, "Request human takeover"):
            await self.cur_user_log.set_state(
                status="SRC 无法继续执行任务, 需要用户接管"
            )
        elif _has_structured_src_log(log_content, "Close game during wait"):
            await self.cur_user_log.set_state(status="Success!")
        elif (
            _has_structured_src_log(log_content, "[src] exited")
            or not await self.src_process_manager.is_running()
        ):
            await self.cur_user_log.set_state(status="SRC 在完成任务前中止")
        elif _has_structured_src_log(
            log_content, "Please switch to a supported page before starting SRC"
        ):
            await self.cur_user_log.set_state(status="SRC 启动时游戏停留在不支持的页面")
        elif _has_structured_src_log(log_content, "CRITICAL"):
            await self.cur_user_log.set_state(status="SRC 发生严重错误")
        elif (
            time.monotonic() - self._last_progress
            > self.script_config.run.run_time_limit * 60
        ):
            await self.cur_user_log.set_state(status="SRC 进程超时")
        else:
            await self.cur_user_log.set_state(status="SRC 正常运行中")

        logger.debug(f"SRC 脚本日志分析结果: {self.cur_user_log.status}")
        if self.cur_user_log.status != "SRC 正常运行中":
            logger.info(f"SRC 脚本任务结果: {self.cur_user_log.status}, 日志锁已释放")
            self.wait_event.set()

    def _replay_before_stop(self, *, final: bool = True):
        return self._replay.before_stop(
            failed=final
            and self._replay.started
            and not self.run_book
            and not self.cancelled
            and self.script_config.run.failure_replay_enabled
        )

    async def finish(self):

        if self.check_result != "Pass" or not self.prepared:
            return

        # 结束各子任务
        try:
            await asyncio.wait_for(
                self.src_log_monitor.stop(),
                timeout=_FINAL_CLEANUP_TIMEOUT_SECONDS,
            )
        except Exception as e:
            logger.opt(exception=True).warning(f"停止 SRC 日志监控失败: {e}")
        self.process_cleanup_success = False
        async with self._replay_before_stop():
            cleanup_success = await kill_src_processes(
                self.src_process_manager,
                src_exe_path=self.src_exe_path,
                src_root_path=self.src_root_path,
                src_set_path=self.src_set_path,
                webui_port=self.src_webui_port,
                listener_wait_timeout=2.0,
                expected_installation_id=self.src_installation_id,
            )
        self.process_cleanup_success = cleanup_success
        if not cleanup_success:
            await self._handle_process_cleanup_failure()
        if (
            self.script_config.run.task_transition_method == "ExitEmulator"
            and not await self._close_emulator()
        ):
            self.run_book = False
            await self.cur_user_log.set_state(status="模拟器关闭失败")

        del self.src_process_manager
        del self.src_log_monitor

        if self.run_book:
            if (
                self.cur_user_config.data.proxy_times == 0
                and self.cur_user_config.info.remained_day != -1
            ):
                self.cur_user_config.info.remained_day = (
                    self.cur_user_config.info.remained_day - 1
                )
                await self.cur_user_config.commit()
            self.cur_user_config.data.proxy_times = (
                self.cur_user_config.data.proxy_times + 1
            )
            await self.cur_user_config.commit()
            await self.cur_user_item.set_state(status="完成")
            logger.success(f"账号 {self.cur_user_uid} 的自动代理任务已完成")
        else:
            logger.warning(f"账号 {self.cur_user_uid} 的自动代理任务未完成")
            await self.cur_user_item.set_state(status="异常")

        if (
            self._user_scripts_started
            and self.cur_user_config.info.if_script_after_task
        ):
            try:
                await execute_script_task(
                    self.cur_user_config.info.script_after_task, "脚本后任务"
                )
            except Exception as error:
                logger.opt(exception=True).warning(f"账号任务后脚本执行失败：{error}")
                await self.cur_user_log.append_content(
                    f"账号任务后脚本执行失败：{error}\n"
                )

        history_records = []
        for t, log_item in self.cur_user_item.iter_history_logs():
            if self.cancelled and (
                log_item.status == "SRC 正常运行中"
                or (
                    self.cancelled
                    and log_item is self.cur_user_log
                    and log_item.status == "未开始监看日志"
                )
            ):
                await log_item.set_state(status="任务被用户手动中止")

            was_cancelled = (
                self.cancelled
                and log_item is self.cur_user_log
                and log_item.status == "任务被用户手动中止"
            )
            if len(log_item.content) == 0:
                await log_item.set_state(content=["未捕获到任何日志内容"])
                if not was_cancelled:
                    await log_item.set_state(status="未捕获到日志")

            history_records.append(
                HistoryWrite(
                    time=t.astimezone(UTC4),
                    username=self.cur_user_item.name,
                    script_name=self.script_info.name,
                    status=(
                        "success"
                        if log_item.status == "Success!"
                        else "cancelled"
                        if was_cancelled
                        else "error"
                    ),
                    message=log_item.status,
                    logs="".join(log_item.content),
                )
            )

        if history_records:
            if not self.cancelled:
                self._replay.attach(history_records)
            await save_history(history_records)

        if self.run_book:
            try:
                await asyncio.wait_for(
                    Notify.send_notice(
                        LocalNotice(
                            title="成功完成一个自动代理任务！",
                            message=f"已完成账号 {self.cur_user_item.name} 的自动代理任务",
                            ticker=f"已完成 {self.cur_user_item.name} 的自动代理任务",
                            duration_seconds=3,
                        )
                    ),
                    timeout=_FINAL_NOTIFICATION_TIMEOUT_SECONDS,
                )
            except Exception as e:
                logger.opt(exception=True).warning(f"推送系统通知时出现异常: {e}")

        statistics = {
            key: value.value
            for key, value in aggregate_data(
                [
                    HistoryAggregationItem(time=record.time, data=record.data)
                    for record in history_records
                ]
            ).data.items()
        }
        statistics["user_info"] = self.cur_user_item.name
        statistics["start_time"] = self.user_start_time.strftime("%Y-%m-%d %H:%M:%S")
        statistics["end_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        statistics["user_result"] = (
            "代理任务全部完成" if self.run_book else self.cur_user_item.result
        )

        # 判断是否成功
        success_symbol = "√" if self.run_book else "X"

        try:
            await asyncio.wait_for(
                Notify.push_statistics_report(
                    payload=build_script_statistics_payload(
                        title=f"{datetime.now().strftime('%m-%d')} |{success_symbol}|  {self.cur_user_item.name} 的自动代理统计报告",
                        message=statistics,
                        result_label="SRC脚本执行结果",
                    ),
                    user_config=self.cur_user_config,
                    task_info=self.task_info,
                ),
                timeout=_FINAL_NOTIFICATION_TIMEOUT_SECONDS,
            )
        except Exception as e:
            logger.opt(exception=True).warning(f"推送通知时出现异常: {e}")
            try:
                await asyncio.wait_for(
                    Publisher.send(
                        id=self.task_info.task_id,
                        type="task.notice",
                        data=WSTaskNoticeData(
                            level="error", message=f"推送通知时出现异常: {e}"
                        ),
                    ),
                    timeout=_FINAL_REPORT_TIMEOUT_SECONDS,
                )
            except Exception as report_error:
                logger.opt(exception=True).warning(
                    f"上报 SRC 通知异常失败: {report_error}"
                )

    async def _handle_process_cleanup_failure(self) -> None:
        """记录 SRC 进程清理失败，并确保任务不会被标记为完成。"""

        self.run_book = False
        self.process_cleanup_success = False
        await self.cur_user_item.set_state(status="异常")
        await self.cur_user_log.set_state(status="SRC 进程清理失败")
        if not self.cur_user_log.content:
            await self.cur_user_log.set_state(content=["未能完全中止 SRC 进程"])

        logger.warning(f"账号 {self.cur_user_uid} 的 SRC 进程未能完全中止")
        if self._process_cleanup_failure_reported:
            return

        self._process_cleanup_failure_reported = True
        try:
            await asyncio.wait_for(
                Publisher.send(
                    id=self.task_info.task_id,
                    type="task.notice",
                    data=WSTaskNoticeData(
                        level="error",
                        message="未能完全中止 SRC 进程，请关闭 SRC 后重试",
                    ),
                ),
                timeout=5,
            )
        except Exception as e:
            logger.opt(exception=True).warning(f"上报 SRC 进程清理失败时出现异常: {e}")

    async def on_crash(self, e: Exception):
        await self.cur_user_item.set_state(status="异常")
        logger.opt(exception=True).warning(f"自动代理任务出现异常: {e}")
        try:
            await asyncio.wait_for(
                Publisher.send(
                    id=self.task_info.task_id,
                    type="task.notice",
                    data=WSTaskNoticeData(
                        level="error", message=f"自动代理任务出现异常: {e}"
                    ),
                ),
                timeout=5,
            )
        except Exception as report_error:
            logger.opt(exception=True).warning(
                f"上报 SRC 自动代理异常失败: {report_error}"
            )
