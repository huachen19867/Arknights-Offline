# 第三方来源和许可说明

本仓库整理于 2026-12-25，公开版对原有离线实现做了路径配置、凭证外置、测试数据隔离与文档重写。项目的 GPLv3 代码与衍生部分保留 [GNU GPL 第 3 版全文](LICENSE)。既有作者和权利人的署名及声明继续有效。

## 代码与规则来源

[OpenDoctoratePy-EX-Public](https://github.com/jiellll1219/OpenDoctoratePy-EX-Public/tree/fcce42d48b8c4ead3aeb3f9628db91d3009f5db7) 提供了协议、事件选择、分队和难度相关参考。这里将事件规则、动作处理和存储分开，并增加多主题状态校验和结算回放。上游采用 GPLv3。

[openbachelors-roguelike](https://github.com/DDD27433/openbachelors-roguelike/tree/4101e6f1c5d13869b2bc84cb76462388614f49b9) 提供难度和战斗效果规则参考。这里将相关数值整理为按主题与难度读取的快照，见 `gm/_roguebuffdata.py`、`gm/data/roguegrade45.json` 和 `gm/roguebuffs.py`。上游采用 GPLv3。

[LocalArknights](https://github.com/loongling/LocalArknights/tree/c53787baddd65ab6b465c9f6074f705b7790b324) 是 Java 集成补丁的基线。上游项目和相应文件的权利归各自作者。仓库仅提供本次集成所需的改动及两个辅助类，未附项目整包、构建产物或运行配置。

## 数据与资料

Windows 启动器按需从各自发布站获取 CPython 嵌入版、MinGit、Eclipse Temurin JDK、MySQL Community Server、Apache Maven 和 Python 依赖。它们各自的许可和声明随上游包保留。Java 侧按上述固定基线构建，启动器另行限制监听地址、关闭请求正文记录和资源下载入口。首次安装还会从 [ArknightsGameData V080](https://github.com/Kengxxiao/ArknightsGameData/tree/9aeb1e8b025ba6719a299dd915161b92a989af3e) 获取 [清单](launcher/tables.json) 所列文件。请先确认你有权使用相关材料。

[路标档案馆](https://www.lubiao.wiki/) 的社区观测用于黑流地图拓扑及部分候选池。样本频率无法证明官方生成概率。[PRTS](https://prts.wiki/) 用于核对事件、敌人和收藏品文案。[ArknightsGameData](https://github.com/Kengxxiao/ArknightsGameData/tree/bee3f83c5d60590b5e1cd42b8d09d00ce3) 用于整理关卡与奖励索引。规则文件中的来源字段和校验值便于追溯。未包含完整游戏数据表或客户端素材。

《明日方舟》名称、商标、角色、世界观、游戏程序和资源归相应权利人所有。涉及第三方内容时，请自行核实授权范围。项目许可证不代表第三方授予了对应内容的使用权。
