# AI文件库·空投箱助手 | Airbox

把多个 AI 工具生成的本地文件放在一个 Windows 面板里查找、预览和取用。原件保留在各自项目里。

![切换来源查看封面、口播稿和 HTML](docs/preview.gif)

按 **Ctrl + Shift + 空格** 唤出面板。左边选工具，点文件预览。把文件图标拖进底部临时中转区，凑齐后一并复制。清空中转区会保留原件。

## 安装

桌面和托盘仍叫「空投箱」。两个包共用桌面程序，请只选一个。已安装的用户先核对原技能 ID 和本机绑定，保留已有设置。

在 [版本下载页](https://github.com/MetalRiver/airbox/releases/latest) 选择对应附件。

- **首次安装**或已使用 `pathorbit-airbox`，下载 [pathorbit-airbox.zip](https://github.com/MetalRiver/airbox/releases/latest/download/pathorbit-airbox.zip)。
- **原 ID 为 airbox**，使用 [airbox.zip](https://github.com/MetalRiver/airbox/releases/latest/download/airbox.zip) 保留原标识。技能广场用户优先从原条目升级。

GitHub 自动打包的 Source code 包含仓库目录，不能直接当技能包导入。

准备好 Windows 10 或 11、Microsoft Edge 和 Python 3.9 或更高版本。首次部署可能联网安装 pystray 和 Pillow。

1. 在 WorkBuddy 技能管理中导入所选的完整 ZIP。
2. 安装后发出下面的请求，或复制[完整安装提示词](docs/install.txt)。
3. 确认需要接入的工具，按客户端提示登录或授权。目录监听需要另外确认。

> 请使用空投箱 Skill，先只读检测本机 AI 工具。等我选择后再部署并配置，保留已有设置。用两个新任务验证收件，告诉我哪些已验证、哪些还需要授权。

也可以把压缩包解到固定位置，双击 start.bat 启动独立面板，再用 connect.bat 连接工具。两种方式选一种，避免启动两份不同的本地库。

## 怎么拿文件

按 **Ctrl + Shift + 空格** 展开或收起。左侧按工具筛选，Ctrl + K 搜索。点文件可预览图片、文本或静态 HTML。「定位」回到原文件夹。把图标拖入中转区后可批量复制，清空中转区会保留原件。

![临时中转区实机演示](docs/drag.gif)

## 适用范围

- 连接器交付的是本机成品路径。普通聊天文字和云端链接不会自动变成本地文件。
- WorkBuddy、豆包本地工作模式、Codex、ZCode、MiniMax Code 和 DeepSeek Harness 有本机收件记录。其他电脑需要重新核对客户端版本、开关和权限。
- 千问工作模式可选择监听默认目录的新增文件。不会补扫历史或子目录，手动放入的文件也可能被收录。
- 索引存储在本机。请勿在问题反馈中粘贴个人路径、令牌、数据库和完整配置。

## 维护与验证

仓库中的 pathorbit-airbox 文件夹是可分发的技能源码。使用 Python 3.9+ 在仓库根目录运行 `python -B build.py`，在 dist 中生成两个 ZIP 和 SHA256SUMS.txt。仅打包 files.json 中列出的文件。新增资源后需要同步检查清单。

验收时用两个新任务按客户端默认位置分别生成不同名称的文本文件，不提示交付。检查工具归属、预览、定位和批量复制。按 Esc 收起再唤醒，确认设置可点。

[使用说明](pathorbit-airbox/README.md) · [技能定义](pathorbit-airbox/SKILL.md) · [WorkBuddy 技能规范](https://open.workbuddy.cn/docs/skill)

## 许可

[MIT](LICENSE) · 途有引力 PathOrbit
