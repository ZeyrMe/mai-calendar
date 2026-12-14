# 麦记（麦麦日历与待办提醒）

为麦麦提供中国法定节假日调休自动同步、农历与二十四节气、生日倒计时及待办提醒：区分本人日程、双方约定、帮人提醒与日常关心，支持 QQ 群聊/私聊白名单、聊天工具调用与 WebUI 管理。

![Version](https://img.shields.io/badge/version-0.4.2-brightgreen)
![MaiBot](https://img.shields.io/badge/MaiBot-1.4.8%2B-2f81f7)
![SDK](https://img.shields.io/badge/SDK-2.23.0-0e8a16)
![Python](https://img.shields.io/badge/Python-3.12%2B-3776ab)
![Standalone](https://img.shields.io/badge/独立运行-支持-blue)
![License](https://img.shields.io/badge/License-MIT-lightgrey)

| 项目 | 说明 |
|---|---|
| 当前版本 | `0.4.2` |
| 兼容范围 | MaiBot `1.4.8+` / SDK `2.23.0` |
| 额外依赖 | `chinese-calendar`、`lunar-python`、`httpx` |
| 问题反馈 | [GitHub Issues](https://github.com/ZeyrMe/mai-calendar/issues) |

## 功能介绍

- **年度调休自动缓存**：自动拉取并本地缓存年度法定节假日与补班 JSON，不依赖每年升级 Python 包，断网时自动退回本地节假日库。
- **公历、农历与节气**：内置二十四节气和常见传统/公历节日，区分普通工作日、调休补班、法定假日与普通周末并提供简洁农历短称；个人生日与纪念日显式区分 `solar`（公历）与 `lunar`（农历），不瞎猜换算。
- **按自然日运行与提醒记录**：严格按本地自然日与当前会话隔离。默认到点仅向对话上下文提供可自定义的提醒参考；分别记录准点提醒、迟到补提与已错过事项，后续聊到时可查询核对当时是否提醒过。
- 对话工具直接接收标准时间、常见口语时间或 `in_minutes` / `in_days` + `at_time` 相对偏移。对话中提出单次双方约定时先查 `mai-day` 档期，确认时再核对本地待办和作息档期。未安装或未启用作息插件时，仍可独立管理待办。已连接的作息插件查询失败或回执为空时会提示重试。
- 生活台和 `manage_todos` 都支持按天、周、月重复。生活台还可下载 iCalendar 文件，供手机日历等应用导入。

## 效果示例

- **日期与调休查询**：问“明天放假吗”或“周末调休吗”时，优先按手动覆盖和本地缓存的年度调休表返回准确结果，并附带节气或农历节日。
- **约时间与待办确认**：聊天约好“明晚 8 点一起打游戏”会先检查未来档期并记为待确认的 `mutual` 约定，双方谈妥后即可确认生效；帮朋友记提醒记为 `other`，不占用自己日程。
- **迟到补提与核对提醒记录**：错过 15 分钟准点窗后，接下来 6 小时内聊到时会收到迟到参考顺嘴补提；若几天后对方问“是不是忘了提醒我”，查询记录即可确认当时是否确实提过。
- **日常关心（`care_note`）**：对方随口提过“下周三体测”，到了周三前后的时间窗口内，对方再次说话时才会顺便提示关心一句。

## 如何使用

1. **安装插件**（通过插件市场安装时会自动安装依赖；手动克隆需确认宿主的 Python 环境已安装 `chinese-calendar`、`lunar-python` 和 `httpx`）：
   ```bash
   cd /path/to/MaiBot/plugins
   git clone https://github.com/ZeyrMe/mai-calendar.git
   ```
2. 重启后打开 **麦记** 配置页，确认 **本地时区**（默认为 `Asia/Shanghai`），在 **重要日子与生日** 中添加生日或倒计时（农历生日将历法选为 `lunar`）。
3. 可在控制台面板查看当前公农历状态、调休缓存年份与合并后的生效待办，也可点击 **同步年度调休表** 立即更新；若需要由插件到点主动另发提醒消息，可在高级设置打开 **插件主动发提醒**。

## 使用前注意

- **提醒方式与防炸群**：默认在聊天里自然提醒并据实核对发出去的回复是否提起待办；开启 `native_reminder_enabled` 后才会主动另发消息，且优先用会话人设生成，超期未提会自动转为“已遗忘”记录，停机重启也不会把几天前的旧提醒一口气刷屏发出。
- **确认双方约定**：对话中提出双方约定后会先记为待确认（未确认前不锁日程）。默认双方聊妥即可在原会话直接确认；如开启 `require_admin_confirm`，则统一等待管理员用命令确认。
- **配置与命令共管**：在 WebUI 配置页修改或删除初始待办后，后台生效列表会自动同步更新或移除，可在状态面板查看全部待办。
- **断网与调休源**：日常运行只读本地磁盘缓存的年度 JSON，完全断网也能自动退回到内置节假日库或星期推算；调休联网同步默认跟随系统或容器代理（可在「网络与代理」调整）。
- MaiBot 1.4.8 上，跨插件生活台和服务消息来源需要套件的 `tools/patch_host_linkage.py` 宿主补丁。`panel_snapshot` 与 `panel_action` 仅供获准的生活台使用。主动提醒以实际发送回执记账，若送达后尚未写入记录就发生异常退出，恢复时可能再次提醒。

## 时间与提醒会话

对话工具、生活台和普通管理命令均可直接使用 `晚上8点`、`明天 20:00`、`周五晚上八点半`、`02-29 09:00` 等时间，无需配置模型。若现在是 23:30，`晚上8点` 会取次日 20:00，`今晚八点` 会提示时间已过。省略年份的 2 月 29 日会取下一次有效闰日。结束时间只写时刻时，从开始时间起计算下一次该时刻。也可以指定完整日期和时区。

生活台添加待办时可选择宿主已有的群聊或私聊。日历使用 `chat.get_all_streams` 核验会话和生效范围，私聊的提醒对象必须与该会话用户一致。只填写提醒对象而未选择会话时，待办仍会保存，符合条件的事项可导出，但不会向聊天中注入提示或主动发消息。绑定会话后默认只提供被动提示，主动发送还需开启 `native_reminder_enabled`。配置了多个重复事项时，每次都沿用选定的会话。

## 重复待办与导出

用 `manage_todos(action="add", owner_type="self", text="周报", in_days=1, at_time="16:00", repeat="weekly", repeat_count=4)` 添加连续四周的待办。`repeat` 可填 `daily`、`weekly`、`monthly`，重复次数为 2 到 12 次，包含首次。默认 `none` 对应一次。每月 31 日遇到小月会选该月最后一天，再遇大月仍取 31 日。每次沿用本地时刻，遇到夏令时缺失或重复的时刻会提示调整。

重复的个人安排（`self`）和双方约定（`mutual`）在写入前逐次核对本地待办和作息档期。任一次与已确认的刚性安排冲突，整组都不会写入。每次有独立编号、提醒和完成状态，可按 `occurrences` 中的编号分别操作。对话中提出的双方约定需逐次确认，确认时重新检查当次档期。若期间新增冲突，仅该次保留待确认状态，已确认的其他次数不受影响。

在生活台选择导出 iCal，可下载 `mai-calendar.ics`。导出所有会话及未绑定会话中状态为 `open`、已确认、有起止时间且尚未结束的待办，排除 `care_note`。导出结果含事项正文，请妥善保管。时间以 UTC 表示，日历应用会按设备时区展示。导出的是一次快照，后续修改需重新导出。

<details>
<summary>config.toml 配置示例</summary>

```toml
enabled = true
timezone = "Asia/Shanghai"
enable_solar_terms = true
enable_traditional_lunar_holidays = true

[[dates]]
title = "老朋友生日"
date = "2000-08-15"
calendar = "lunar"
yearly = true
kind = "birthday"
reminder_days = 3

[[workday_overrides]]
date = "2026-10-10"
is_workday = true
```

</details>

## 配置说明

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `dates` | `[]` | 重要日期、生日与倒计时，需显式指定公历或农历 |
| `holiday_sync` | 自动开启 | 高级设置：年度调休 JSON 镜像同步与本地缓存配置 |
| `workday_overrides` | `[]` | 高级设置：优先级最高的工作日/休息日手动覆盖 |
| `care_note_enabled` | `true` | 高级设置：是否记录并在时间窗口内提示日常关心事项 |
| `native_reminder_enabled` | `false` | 默认只在对话中提供提醒参考；开启后由插件主动发送到点提醒 |
| `use_chinese_calendar` | `true` | 高级设置：断网且无 JSON 缓存时使用本地 `chinese-calendar` 兜底 |

## 命令与工具

| 类别 | 名称 / 格式 | 说明 |
|---|---|---|
| 对话工具 | `query_calendar(range="today")` | 查询 `today`、`week` 或指定日期的历法、节气、调休和待办 |
| 对话工具 | `manage_todos(action, owner_type, text, start, end, ...)` | 新增、列出或完成 `self` / `mutual` / `other` / `care_note` 事项 |
| 管理命令 | `/待办 + <self\|mutual\|other> <开始> [结束] <内容>` | 支持标准时间、常见口语时间或 `+30m`，如 `/待办 + other 明晚八点 取餐`。仅管理员可用，省略结束时间时默认持续 60 分钟 |
| 管理命令 | `/待办 + <self\|mutual\|other> 自然 <时间表达>\|<事项>` | 可选口语录入：仅管理员可用；需在本地 `config.toml` 设置 `natural_command_model`，解析后先保存为待确认，再由管理员确认 |
| WebUI 控件 | `同步年度调休表` / `刷新今日历法` / `清理已完成或过期待办` | 查看今日日历状态，手动拉取调休数据或清理旧待办 |

<details>
<summary>开发与自检</summary>

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r .github/requirements-ci.txt
.venv/bin/python scripts/check.py
```

</details>

## 联动与同系列插件

本插件可单独使用；与同系列插件一起安装时会自动联动：

- **搭配 `mai-day`** 自动提供当日节假日和调休判断，将已确认的 `self` / `mutual` 待办同步到生活日程。创建和确认前会核对作息档期。睡眠时段通过精确文本授权发出到期提醒（观察群除外）。
- **搭配 `mai-circle`**：生效范围支持 `@set:` / `@tag:` 引用；未单独配置管理员时自动继承 `mai-circle` 的管理员名单。

同系列插件：

- [麦设（麦麦人设扩展）](https://github.com/ZeyrMe/mai-profile) — 分栏/正文双模式人设与追问松口控制
- [群关系（麦麦人物标识与好感度）](https://github.com/ZeyrMe/mai-circle) — 人物标签、动态好感度与公共集合
- [麦记（麦麦日历与待办提醒）](https://github.com/ZeyrMe/mai-calendar) — 节假日调休自动同步、农历节气与待办提醒
- [更好的麦麦联网搜索](https://github.com/ZeyrMe/better-search) — 免配置开箱可用的多源联网搜索与正文抓取
- [麦麦见闻（资讯订阅与群聊总结）](https://github.com/ZeyrMe/mai-insights) — RSS 与观察群订阅、空闲分享与客观总结
- [麦的一天（麦麦生活日程）](https://github.com/ZeyrMe/mai-day) — 日常作息模板、夜间安静与睡醒消息回顾
