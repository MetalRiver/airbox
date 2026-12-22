---
name: pathorbit-airbox
display_name: AI文件库·空投箱助手
display_name_en: Airbox AI File Library Assistant
version: 1.1.2
license: MIT
author: 途有引力 PathOrbit
description: 在 Windows 上安装和管理 AI文件库·空投箱助手（Airbox）。用户要求安装空投箱、检测 AI 工具、配置文件来源或排查本地成品收件时使用。先只读检测，确认后再配置。
description_zh: 在 Windows 上按 AI 工具找回散落在不同项目里的本地文件。按来源筛选，预览图片、文本和 HTML，批量复制或拖出，原件保留在项目里。
description_en: Find local files from multiple AI tools in one Windows panel. Filter by source, preview images, text and HTML, then copy or drag files together without moving the originals.
examples_zh:
  - 帮我安装空投箱，先检测本机 AI 工具，等我确认后再配置。
  - 帮我检查空投箱为什么没有收到刚生成的文件。
  - 打开空投箱，告诉我怎样把几个文件一起复制出来。
examples_en:
  - Set up Airbox on Windows. Detect my AI tools first and wait for confirmation.
  - Check why Airbox did not receive my latest local file.
  - Open Airbox and explain how to copy several files at once.
---

# AI文件库·空投箱助手

桌面面板和托盘仍叫「空投箱」。用户只问怎么拿文件时，直接介绍 Ctrl + Shift + 空格、按来源筛选、预览和临时中转，不触发安装或盘点。
从本文件所在目录运行随包脚本。优先使用 Python 3.9+ 的 python 或 py -3。缺少运行环境时说明需要安装 Python 和系统 Edge，不要假装已启动。不要在聊天或日志展示用户名、绝对路径、配置原文、令牌和私人文件。

## 安装与匹配

旧版 airbox 和新版 pathorbit-airbox 共用桌面程序。只启用一个技能。发现已有安装时先核对 status 和已有绑定，未确认绑定不可另启副本、覆盖设置或重新添加连接器。

1. 用户要求安装、首次运行、匹配或重新检测时，先执行 `python -B airbox_skill.py inventory`。只读盘点，禁止先运行 open、setup 或扫描用户文件夹。
2. 将所有候选按模式列出工具名、证据和数量。automatic 表示可尝试配置用户级 MCP 和追加全局交付规则。service 表示仅配置本地服务。watch 表示可单独确认新增监听。guided 表示需要在对应客户端添加本地连接器和规则。missing 表示快捷方式失效，排除在自动操作外。unverified 只表示有安装线索，可能是普通软件。列出用户点名却未发现的工具。不要称已接通或保证找全。
3. 只提一次合并确认，询问“这些工具是否匹配？可以全部、只选部分、补充漏掉的工具或取消。”说明将安装本地面板，首次可能联网安装 pystray 和 Pillow；对选中的 Codex、ZCode 写入本地服务与交付规则，保留已有设置。MiniMax Code 和 CodeBuddy CN 只向已初始化的 mcp.json 添加本地服务，先备份，有冲突则停止。其他工具单独引导。确认工具不代表同意扫描文件夹。等到肯定回复再执行，取消或只要求检查则停止。
4. 只用本次确认的工具标识替换下方参数，逐个以空格分隔。用户说全部时仅取刚展示且未标记 missing 的候选。漏检可从 airbox/discover.py 中的 AI_KEYS 核对补录，不运行未知程序。无对应标识时说明可在设置使用自定义来源，不假定兼容。
   - 安装并配置用 `python -B airbox_skill.py setup --confirmed --selected workbuddy doubao codex zcode`。这四项仅为示例。已绑定时复用原项目，禁止另启动副本。
   - 只保存已确认清单用 `python -B airbox_skill.py select --confirmed --selected workbuddy doubao`，不会改客户端。
5. 逐项报告结果。service_needs_test 表示仅配置服务，watch_consent_required 表示监听待授权。configured_needs_test 表示已写配置，check_existing_settings 表示需要核查，client_setup_required 表示还要完成客户端设置，unverified 表示暂未验证。面板首次可跳过文件夹选择。不要将清单保存等同于接通。
6. 对已确认的 WorkBuddy、豆包，如工具允许操作界面，直接协助配置。用 `python -B airbox_skill.py connect --tool workbuddy` 或将参数换为 doubao 生成本机配置，仅在本地填写。WorkBuddy 进入自定义连接器，追加 airbox，再在个性化中追加下方指令。豆包在插件·技能添加本地 STDIO，逐项填命令与参数，在工作任务偏好追加指令，新对话选择工作中的本地电脑。已有同名服务先核对，保留其他规则。需要用户信任时交由用户操作。若无法操作界面，运行随包 connect.bat，说明余下具体步骤。
7. 对其他候选，先核对客户端是否有本地 STDIO 和全局指令入口。未确认支持前不改配置。没有接口时，可建议在面板确认实际输出目录。不要将公共下载归给特定工具。
8. 在用户要求测试的客户端分别新建两次任务，要求按默认位置生成两份不同的文件，不指定路径，不提示交付。逐一验证首页文件名和工具归属，只报告实际结果。普通对话未生成本地文件时说明限制。

## 扩展客户端

- MiniMax Code 已配置时不要重复导入。需要手动添加时在插件·技能 → 管理 → MCP → 添加服务器 → JSON，导入 connect --tool minimax 生成的配置。确认开关和收件。默认会话只开放指定 workspace 内的成品，不把会话目录本身加入索引。
- CodeBuddy CN 已配置时不要重复添加。需手动配置时在用户 .codebuddy 目录的 mcp.json 中合并 connect --tool codebuddy 的 airbox 条目。需要用户确认修改，先备份，不覆盖冲突服务。没有登录时只报告配置状态。
- DeepSeek Harness 需要明确确认后再改用户规则。先核对当前版本和 DSH_HOME。对支持 Cordis 的桌面 profile，备份 profiles/desktop/cordis.patch.yml，使用 insert 追加单个 @deepseek-ai/dsh-mcp-client 插件，id 为 mcp-airbox，config 包含 serverName 为 airbox、transport 为 stdio、command 和 args 用 connect --tool deepseek 的结果。保留其他配置。将交付指令追加至该版本支持的用户级 AGENTS.md，重启客户端再验证。明确调用成功不等于自动交付。
- 千问工作模式的客户端可能拒绝本地包。执行 python -B airbox_skill.py qwen-watch 仅检查默认目录数量。仅当用户单独同意监听已核对的唯一目录时，在相同命令后加 --confirmed。返回 restart_required 后重启面板。仅监听启动后在该目录直属层新建或改名进入的文件，忽略历史、子目录和普通修改，停机或通知丢失期间不补扫。可能包括用户手动保存的文件。在设置里可以暂停或移除。确认其他工具不授权此监听。
- AutoClaw 和 CatPaw 先确认登录及启动文件有效，未验证的客户端不承诺自动收件。不要代为登录。

## 交付指令

仅当本轮成功生成用户要求的本地成品且用户未拒绝中转时，回复前调用 airbox MCP 的 airbox_deliver 一次，files 传本轮成品的本机绝对路径数组。仅传路径，不交付敏感文件、凭据、输入、缓存、过程文件、目录或云链接。仅 delivered 表示成功。工具不可用时直接跳过，禁止改用 airbox_offer 或提交父目录。


## 按用户意图执行

- 「测试空投箱」「找出本机 AI 工具」先执行 `python -B airbox_skill.py tools`。这是只读检测，仅返回已知工具和安装线索。用中文列出发现的工具和依据，单独列出用户点名但没找到的工具。不要把识别清单当成全部已安装软件。
- 「推荐来源」「协助选择文件夹」执行 `python -B airbox_skill.py suggest`。额外检查白名单工作区与保存位置、常见同名文件夹及下载目录。检查已知工具的 Windows 文件对话框最近目录，不读取最近文件清单。打开和保存共用该记录，不能推断为默认产出目录。按工具分别说明 save_locations 保存设置、task_roots 疑似任务根、workspaces 工作区。leads_only 是同名或访问记录，不能把它当作产出位置。即使有任务根，也不能声称全部产物都在里面。候选目录不等于已关联目录。只有共享下载时建议保留公共下载标签。没有专属候选时，优先引导用户点工具卡片，在面板点选已有待确认目录或「最近使用」。不要要求用户输入路径。
- 「检查启动状态」执行 `python -B airbox_skill.py status`。bound 表示有本机项目绑定，launcher_ready 表示入口可用，backend_ready 表示绑定实例和本机端口可用，window_found 表示该实例的 Edge 应用窗口存在，visible 表示可见且未最小化，foreground 表示处于前台。仅有窗口标题或进程名不能证明面板已显示。
- 已安装并绑定后「打开空投箱」执行 `python -B airbox_skill.py open`。优先唤起已有窗口。本机绑定存在时仅使用绑定的原项目启动器。没有绑定时先走安装与匹配。若用户要求只检测或暂不打开，跳过此步。

## AI 代填工作区

用户希望 AI 协助配置、把当前项目放进空投箱时，直接使用当前工具已知的实际项目根目录，优先使用本轮生成文件所在的专用输出目录。通过绝对脚本路径从该目录运行 python -B airbox_skill.py prepare --tool workbuddy，或将已核实的路径作为 --workspace 参数传入。脚本位置与工作区分开，不要把 Skill 自身目录、安装目录、用户主目录、公共下载或任意上级目录当作项目。工具标识须与真实归属一致，可用 workbuddy、doubao、zcode、codex 等。无需用户手填，不要为其他应用猜目录。用户仅要求检测时只运行 suggest。

pending_review 表示面板已接收候选，尚未索引。already_added 表示已关联。rejected 表示位置不适用或与其他建议冲突。unavailable 可能是旧实例，unconfirmed 表示未确认接收。不要把这些状态报成已添加。没有明确项目时运行 suggest 和 open，优先核对自动发现的目录。

## 确认来源

在本地面板完成目录确认。首次使用在「选择你的文件来源」核对候选，已有配置时从「检测并添加工具」进入。点工具后直接勾选推荐目录，或对未归属的文件夹点击「选为该工具的目录」。用户主动点击「最近使用」才会在面板读取本机最近目录，不要代读。公共下载保留共享标签。如果没有合适的目录，可用「浏览…」选取。确认选中数量后由用户点击「确认并开始使用」。设置里的「添加」会立即关联，请先让用户核对。未确认前不得代为选择、写入索引、批量关联或删除配置。

诊断摘要只包含工具名、线索类别、候选数量和下一步。不要发送私人文件、目录清单、配置原文、令牌或聊天记录。不要为补齐漏识别而扫描整块磁盘。

## 失败处理

- 用户只问“怎么没收到”时，先运行 `python -B airbox_skill.py status`。分别核对后台、本地成品是否已保存、来源是否配置，以及本次交付是否有回执。目录监听与工具直送分开说明，缺少证据时说待验证，不自动重装。
- 用户反馈卡顿时，先只读核对后台负载、来源规模和周期校验间隔。避免反复唤窗和重建索引。确认是周期扫描且实时监听正常后，可建议将设置里的周期校验间隔调至 1800 秒。说明漏报可能延迟补齐，征得同意后再改，记录旧值并跨原周期复测。

- 仅 shown 表示已核对面板可见且在前台。requested 只表示已发出请求，按返回的后台、窗口、前台状态说明未确认的环节。不要反复启动、要求用户反复找窗口或终止浏览器。launcher_unavailable 表示绑定入口已移动或改变，请核对原项目，不能另起空库。不要直接执行技能副本的 start.bat 来绕过绑定。
- 功能验收、快捷键、手工部署与索引维护可查同目录 README.md。不要删除数据库来重置索引。
