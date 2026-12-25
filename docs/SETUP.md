# 从本地测试到服务集成

[返回首页](../README.md)

## 先决定要运行到哪一步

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

## 本地服务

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

本地 API 默认连接 `127.0.0.1:10029` 的 Java 服务，监听 `127.0.0.1:10030`。GM 页监听 `127.0.0.1:8899`。数据库连接使用本机 3306 端口。启动前应通过本地密钥管理或仅在当前会话中提供以下环境变量。

`ARK_DB_USER` 和 `ARK_DB_PASSWORD` 是独立测试库的用户名和密码。缺少它们时数据库访问会停止。`ARK_DB_DATABASE` 默认为 `arknights`。`ARK_EXCEL_DIR` 指向你的本地数据表。`ARK_BATTLE_PREFIX` 只用于已授权环境下的战报兼容，仓库不提供真实参数。基础测试无需配置任何凭据。

用两个已配置好环境的终端分别运行 `.\.venv\Scripts\python.exe -m gm.shim` 和 `.\.venv\Scripts\python.exe -m gm.server`。运行后在本机访问 [GM 页面](http://127.0.0.1:8899/)。退出时在对应终端按 Ctrl+C。不要将管理页面或 API 暴露在公网。

## 修改与反馈

建议在改动前保留一份最小合成输入，记录动作路径、触发前的状态、期望变化和重复提交时的行为。提交前检查 `git diff --cached --stat`，尤其注意本地数据、自动备份、凭证和日志。报告问题时参考 [安全说明](../SECURITY.md)。
