# 从本地测试到服务集成

[返回首页](../README.md)

## 一键启动本地后台

Windows x64 用户可在完整解压后双击根目录的 `启动离线后台.cmd`。安装在当前用户的 `%LOCALAPPDATA%\Arknights-Offline` 下，所有版本共用此目录。没有安装游戏也能使用本地后台。

第一次运行需要访问 Python.org、GitHub、PyPI 文件站、MySQL 归档站和 Maven Central。首次编译可能需要几分钟。若网络中断，可重开启动器复用已经校验的下载。请勿用来历不明的整合包替换依赖。运行库和 56 张数据表的来源、版本与 SHA-256 见 [依赖清单](../launcher/packages.json)、[表清单](../launcher/tables.json) 和 [Python 引导入口](../启动离线后台.cmd)。

启动器读取固定的 LocalArknights 源码和初始数据，在独立目录应用补丁并编译。V080 表仅更新本地服务副本，源石锭说明随表应用。启动器会建立专用账号、随机生成本机凭据，在第一次加载存档时通过本地接口登录和同步。没有提供完整游戏资源、客户端连接适配或真实战报配置。官服客户端仍按原有方式登录，不能用于验证这个后台。

启动器使用 127.0.0.1 上的 13316（MySQL）、18029 和 18650（Java）、18030（本地 API）、18899（GM）。端口冲突会停止启动，不会关闭已有服务。GM 定时任务默认关闭。请在个人电脑上运行，不要共享端口。本地服务没有为多用户环境设计，能访问这些端口的其他本机程序也可能改动测试数据。

### 客户端资源检查

启动器会查找鹰角启动器登记的游戏目录，优先使用热更清单和热更场景，再检查基础包。需要指定安装位置时，在 PowerShell 中把下方示例路径改成包含 `Arknights.exe` 和 `Arknights_Data` 的目录。指定后只检查该位置。

```powershell
$env:ARK_CLIENT_DIR = "D:\Games\Hypergryph Launcher\games\Arknights"
.\启动离线后台.cmd --client-only
```

单独检查只需要启动器自带的 Python 引导步骤，不建库，不启动客户端或后台。程序在本机比较 V080 清单中 81 个黑流主场景的名称、解包大小和校验值，再核对已安装文件的长度与文件头。它不会扫描账号、读取登录令牌、复制资源或上传路径。显示 81/81 也不代表所有游戏资源完整、客户端版本完全匹配或可离线登录。热更清单存在但不可读时会停止使用该目录，避免拿基础包掩盖损坏的热更文件。

正常启动后台时，相同检查会自动运行。可用的场景路径将供黑流金雾和熄日余径选关时只读查询。资源文件始终由原客户端管理。更新游戏后请重新启动本地后台，让它重新核对清单。

若要了解本地账号由谁创建、游戏界面如何使用后台返回的数据，以及哪些功能还需要实机验证，请参阅[客户端接入思路](CLIENT.md)。

### 退出、更新和备份

在启动窗口按 Enter，等窗口退出后再备份。请将 `%LOCALAPPDATA%\Arknights-Offline` 整个目录作为私密数据保存，尤其是 `mysql-data`、`local.json` 和 `app\gm`。同一 Windows 账号下解压新版源码后可继续用这份数据。删除项目 ZIP 或解压目录不会清除存档。不要单独删除 local.json 或把运行目录提交到仓库。

### 排查启动问题

运行日志位于上面目录的 `logs` 文件夹。下载或构建失败先看 `build.log` 和 `launcher.log`，建库失败看 `init.log`、`mysql.log`，开服失败看 `java.log`、`shim.log` 和 `gm.log`。若提示缺少 VCRUNTIME 或 MSVCP 组件，请使用微软官方的 [Visual C++ x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe)。切勿上传完整日志或配置。

在项目目录执行 `.\启动离线后台.cmd --check` 可跑一次实际安装和启动检查。该命令会联网补齐缺失依赖、在首次运行时建库并初始化账号，检查 GM 可见性后退出，不会打开浏览器。若只想做无网络、无存档写入的检查，请用首页的单元测试。

## 手动集成

只看规则和基础测试时，按照首页命令运行即可。要重放完整事件，需要与 V080 匹配的本地 JSON 表。要运行账号和 GM 功能，还需要兼容的 Java 服务与独立的 MySQL 测试库。以下示例均在仓库根目录的 PowerShell 中执行。

## 使用已有数据回放

建议使用 Python 3.12 和独立虚拟环境。路径示例中的 `D:\offline-data\excel` 是你自己的数据目录，至少应包含 `roguelike_topic_table.json`、`character_table.json` 等匹配版本的完整表集。公招还会读取该目录上一级的 `normalGacha.json`。请将数据保存在仓库之外。

```powershell
python -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
$env:ARK_EXCEL_DIR = "D:\offline-data\excel"
& $python -B -X utf8 tools/verify_classic_protocol.py
& $python -B -X utf8 tools/verify_classic_endings.py 42 52
```

`42`、`52` 分别表示第四和第五主题的第二结局。上面的回放在内存中使用合成账号，结算样本只使用测试参数。运行前若已有生产环境变量，请切换到独立的测试终端。

如果报缺少表文件，请核对 `ARK_EXCEL_DIR` 是否直接指向含 JSON 的目录。如果报枚举或物品不存在，请先排除不同版本混用。某些黑流关卡会检查本地可用的场景文件，缺少资源时无法完整验证。

## 源石锭文案

先在有写入权限的表副本上预览。第一条命令不写入，第二条使用 `--apply` 更新。再次预览应显示 `verified`。

```powershell
python -B -X utf8 tools/gold_notice.py --excel $env:ARK_EXCEL_DIR
python -B -X utf8 tools/gold_notice.py --excel $env:ARK_EXCEL_DIR --apply
```

脚本只处理 `roguelike_topic_table.json` 中各主题的 `goldItemId` 和可选的旧版 `roguelike_table.json` 中的 `gold`。文案与首页引用一致。已有其他自定义介绍时，脚本会拒绝覆盖。备份写入本仓库的 `server/backups/gold-时间戳/`，该目录已忽略。恢复时关闭正在写入的服务，将备份中的同名文件复制回原目录。其他程序缓存了旧数据时，需要在安全时机重新加载。

脚本不修改客户端，也不处理签名资源。若表已校验而游戏仍显示原文，需要由支持文本覆盖的客户端自行加载相同文案。

## 手动构建本地服务

Java 侧基线为 [LocalArknights c53787b](https://github.com/loongling/LocalArknights/tree/c53787baddd65ab6b465c9f6074f705b7790b324)。准备好有权使用的干净副本、JDK 17 和 Maven。建议保留原工作树，在独立副本中应用补丁。先确认提交号和工作树，再运行下列命令。若检查失败，停止应用并核对基线。

```powershell
$java = "D:\offline-lab\LocalArknights"
$patch = (Resolve-Path integration/localarknights.patch).Path
git -C $java rev-parse HEAD
git -C $java status --short
git -C $java apply --check $patch
if ($LASTEXITCODE -ne 0) { throw "补丁与当前版本不匹配" }
git -C $java apply $patch
if ($LASTEXITCODE -ne 0) { throw "补丁应用失败" }
$folder = "src/main/java/com/hypergryph/arknights/core/function"
Copy-Item -Path "integration/$folder/Char*Resolver.java" -Destination "$java/$folder/"
```

完成后按上游项目说明在本地构建并配置测试库。公开仓库不附带上游配置、数据库、游戏登录环境或客户端。补丁为当前基线的增量，完整联调仍取决于你自己的合法环境。

手动运行时，本地 API 默认连接 `127.0.0.1:10029` 的 Java 服务，监听 `127.0.0.1:10030`。GM 页监听 `127.0.0.1:8899`。数据库连接默认使用本机 3306 端口，可用 `ARK_DB_PORT` 指定。启动前应通过本地密钥管理或仅在当前会话中提供以下环境变量。

`ARK_DB_USER` 和 `ARK_DB_PASSWORD` 是独立测试库的用户名和密码。缺少它们时数据库访问会停止。`ARK_DB_DATABASE` 默认为 `arknights`。`ARK_EXCEL_DIR` 指向你的本地数据表。`ARK_BATTLE_PREFIX` 只用于已授权环境下的战报兼容，仓库不提供真实参数。基础测试无需配置任何凭据。

用两个已配置好环境的终端分别运行 `.\.venv\Scripts\python.exe -m gm.shim` 和 `.\.venv\Scripts\python.exe -m gm.server`。运行后在本机访问 [GM 页面](http://127.0.0.1:8899/)。退出时在对应终端按 Ctrl+C。不要将管理页面或 API 暴露在公网。

## 修改与反馈

建议在改动前保留一份最小合成输入，记录动作路径、触发前的状态、期望变化和重复提交时的行为。提交前检查 `git diff --cached --stat`，尤其注意本地数据、自动备份、凭证和日志。报告问题时参考 [安全说明](../SECURITY.md)。
