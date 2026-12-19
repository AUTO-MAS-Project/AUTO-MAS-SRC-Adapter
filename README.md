<!-- auto-mas:i18n
{"display_name_i18n":{"de_DE":"StarRailCopilot-Adapter","sv_SE":"StarRailCopilot-adapter","zh_TW":"SRC 專項","zh_CN":"SRC 专项","en":"StarRailCopilot adapter","ja":"StarRailCopilot アダプター"},"description_i18n":{"de_DE":"Startet StarRailCopilot für Konten, bearbeitet Konfigurationen und stellt Sicherungen wieder her.","sv_SE":"Kör StarRailCopilot för konton, redigera konfigurationer och återställ säkerhetskopior.","zh_TW":"使用 SRC 執行星穹鐵道託管、編輯帳號配置和恢復備份。","zh_CN":"使用 SRC 执行星穹铁道托管、编辑账号配置和恢复备份。","en":"Run StarRailCopilot accounts, edit configurations and restore backups.","ja":"StarRailCopilot の実行、設定編集、バックアップの復元を行います。"},"tags_i18n":{"de_DE":["Star Rail","Skriptadapter"],"sv_SE":["Star Rail","Skriptadapter"],"zh_TW":["星穹鐵道","腳本轉接"],"zh_CN":["星穹铁道","脚本适配"],"en":["Star Rail","Script adapter"],"ja":["スターレイル","スクリプト"]}}
-->

# AUTO-MAS SRC Adapter

从 AUTO-MAS 插件中心安装并启用 SRC 专项。新建托管时选择已安装的 StarRailCopilot 目录和模拟器，所有账号共用托管选定的模拟器实例。在账号页打开 SRC 原生界面编辑配置。由内置 SRC 升级的托管继续使用已有账号和备份。

当前开发版需要 `auto-mas-core==5.10.0b2.dev6`，从账号页按当前配置来源打开脚本设置。仍使用 5.10.0-beta.1 的用户可继续安装 SRC 0.1.0。仍内置 SRC 的宿主需要先升级到提供插件中心的版本。

开发时将本仓库克隆到配套宿主的 `plugins/src_adapter`，通过插件中心加载。测试时设置 `AUTO_MAS_HOST_SOURCE` 指向宿主检出目录，用宿主的 Python 3.12 环境运行 `python -m pytest tests`。

发布由 AUTO-MAS-Project 的 `publish.yml` 使用 `pypi` 环境与同组织的 PyPI Trusted Publisher 完成。只有匹配包版本的发布标签会上传分发包。

## 发布验收

CI、演练和发布按插件声明的 `auto-mas-core` 依赖匹配主仓 SDK 标签。手动运行 `publish.yml` 可在 Windows 和 Linux 上严格验收，不会上传 PyPI。
