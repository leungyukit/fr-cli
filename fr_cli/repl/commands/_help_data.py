"""
/help 静态数据 —— 新功能列表、命令简报、主题映射、分组命令表

从 fr_cli.repl.commands._common 拆出(原文件 420 行,其中约 165 行是纯数据)。
数据与渲染分离:改文案只动本文件,改排版动 _help_views.py。
"""
from __future__ import annotations

from typing import Dict, List, Tuple

# 最近新加的命令(显示在默认 /help 顶部 / /help new)
# 格式: (命令, 简短说明, 类别)
# 类别用 emoji + 标签:[NEW]新功能 | 推荐 | 实验
_NEW_COMMANDS: List[Tuple[str, str, str]] = [
    ("/insight", "选品洞察提炼(从历史数据提炼爆款规律)", "[NEW]新功能"),
    ("/insight extract", "立即跑一次选品洞察提炼", "[NEW]新功能"),
    ("/insight show / history / sources", "查看 / 历史 / 数据源", "[NEW]新功能"),
    ("/competitor_gaps", "竞品监控能力缺口扫描(dynamic_builder 主动扫领域)", "[NEW]新功能"),
    ("/competitor_gaps scan / show / add", "扫 / 看 / 推 review", "[NEW]新功能"),
    ("/dream", "梦境整理(空闲/每日凌晨自动整理长期记忆)", "[NEW]新功能"),
    ("/mcp_*", "MCP 外部工具(连接外部工具)", "[NEW]新功能"),
]

# 单个命令的简短说明(用于 /help <command>)
_COMMAND_BRIEF: Dict[str, str] = {
    "/insight": "选品洞察提炼 — 跑 /insight extract 从数据源提炼爆款规律,自动注入 MasterAgent prompt",
    "/insight_extract": "立即提炼(等价于 /insight extract)",
    "/insight show": "查看最新洞察",
    "/insight history": "查看历史快照",
    "/insight sources": "列出可用数据源",
    "/competitor_gaps": "竞品监控能力缺口扫描 — 主动发现 dynamic_builder 能力缺口",
    "/competitor_gaps scan": "立即跑扫描",
    "/competitor_gaps show": "看最近报告",
    "/competitor_gaps add": "把指定缺口推到 /hermes review 队列",
    "/competitor_gaps model": "看能力模型",
    "/dream": "立即跑一次梦境整理(空闲看门狗 / 每日凌晨也会自动触发)",
    "/metrics": "运行指标 — 摘要 / JSON / Prometheus 文本",
    "/master": "MasterAgent 主控开关",
    "/model": "切换/配置模型",
    "/key": "设置 API Key",
    "/providers": "管理模型提供商",
    "/mcp_list": "列出 MCP 服务器",
    "/mcp_call": "调用 MCP 工具",
}

# /help <topic> 别名 -> 分类 key(对应 lang/translations 里的 help_detail_<key>)
HELP_TOPIC_MAP: Dict[str, str] = {
    "config": "config", "model": "config",
    "fs": "fs", "file": "fs", "files": "fs",
    "session": "session", "sess": "session",
    "plugin": "plugin", "plugins": "plugin", "skill": "plugin", "skills": "plugin",
    "mail": "mail", "email": "mail",
    "m365": "m365", "microsoft365": "m365", "office365": "m365",
    "cron": "cron", "timer": "cron", "schedule": "cron",
    "web": "web", "search": "web",
    "disk": "disk", "cloud": "disk",
    "vision": "vision", "image": "vision", "see": "vision", "img": "vision",
    "shell": "shell", "matrix": "shell", "cmd": "shell",
    "tools": "tools", "tool": "tools", "invoke": "tools",
    "security": "security", "safe": "security", "sec": "security",
    "app": "app", "launcher": "app", "launch": "app", "open": "app",
    "agent": "agent", "agents": "agent",
    "builtin": "builtin", "builtins": "builtin",
    "dataframe": "dataframe", "data": "dataframe",
    "gatekeeper": "gatekeeper",
    "hermes": "hermes",
    "build": "build", "dynamic": "build",
    "context": "context", "compress": "context",
    "status": "status",
    "stock": "stock",
    "all": "all",
    "new": "_new",  # 特殊:列出新功能
}

# /help all 时依次打印的分类
HELP_ALL_TOPICS: List[str] = [
    "config", "fs", "session", "plugin", "mail", "m365", "cron", "web", "disk",
    "vision", "shell", "tools", "security", "app", "agent", "builtin",
    "dataframe", "gatekeeper", "mcp", "hermes", "build", "context", "status", "stock",
]

# 默认帮助的命令分组(分组名, [(cmd, desc, example), ...])
HELP_GROUPS_ZH: List[Tuple[str, List[Tuple[str, str, str]]]] = [
    ("模型", [
        ("/model", "切换模型", "/model 3  或  /model deepseek:deepseek-chat"),
        ("/model config", "交互式配置向导", "/model config"),
        ("/model list", "列出模型", "/model list"),
        ("/model current", "显示当前", "/model current"),
        ("/model default", "恢复默认", "/model default"),
        ("/providers", "管理提供商", "/providers"),
        ("/key", "设置 Key", "/key sk-xxx"),
    ]),
    ("文件", [
        ("/dir", "列出文件", "/dir"),
        ("/open <file>", "读取文件", "/open README.md"),
        ("/dirs", "挂载目录", "/dirs"),
        ("/rmdir <idx>", "移除挂载", "/rmdir 1"),
        ("/write <file>", "写入文件", '/write a.md "内容"'),
        ("/append <file>", "追加内容", '/append a.md "追加"'),
        ("/delete <file>", "删除文件", "/delete tmp.txt"),
    ]),
    ("会话", [
        ("/new", "新开会话", "/new"),
        ("/save <name>", "保存会话", "/save proj_v1"),
        ("/load <name>", "加载会话", "/load proj_v1"),
        ("/session_list", "列出存档", "/session_list"),
        ("/session_load <n>", "加载存档", "/session_load 2"),
        ("/export", "导出 Markdown", "/export"),
    ]),
    ("Agent", [
        ("/agent_create <n> <desc>", "创建 Agent", "/agent_create coder 编写Python"),
        ("/agent_list", "列出 Agent", "/agent_list"),
        ("/agent_show <name>", "查看 Agent", "/agent_show coder"),
        ("/agent_edit <name> <type>", "编辑设定", "/agent_edit coder persona"),
        ("/agent_run <name>", "运行 Agent", "/agent_run coder"),
        ("/agent_forge <name>", "提取代码", "/agent_forge coder"),
        ("/agent_model <name> [cfg]", "专属模型", "/agent_model coder deepseek:deepseek-chat"),
        ("/agent_team on|off", "团队协作开关", "/agent_team on"),
        ("/master on|off|status", "主控开关", "/master on"),
        ("@local <cmd>", "本地操作", "@local 查看磁盘"),
        ("@remote <srv>", "远程 SSH", "@remote myserver df -h"),
        ("@spider <URL>", "网页爬虫", "@spider https://example.com"),
        ("@db [alias] <q>", "数据库助手", "@db mydb 查询用户"),
        ("@RAG <q>", "知识库问答", "@RAG 部署流程是什么"),
        ("@stock <q>", "股票量化", "@stock 查询茅台股价"),
    ]),
    ("邮件", [
        ("/mail setup", "邮件配置", "/mail setup"),
        ("/mail inbox", "查看收件箱", "/mail inbox"),
        ("/mail read <id>", "读取邮件", "/mail read 1"),
        ("/mail send", "发送邮件", '/mail send a@b.com "主题" "正文"'),
        ("/m365_config", "M365 配置", "/m365_config setup"),
        ("/m365_inbox", "M365 收件箱", "/m365_inbox"),
        ("/m365_read <id>", "M365 读邮件", "/m365_read <message_id>"),
        ("/m365_send", "M365 发邮件", '/m365_send a@b.com "主题" "正文"'),
    ]),
    ("工具", [
        ("/web <query>", "网页搜索", "/web Python 异步"),
        ("/see <img>", "图片分析", "/see photo.jpg"),
        ("/rag_dir <dir>", "设置知识库", "/rag_dir ./docs"),
        ("/rag_sync", "同步知识库", "/rag_sync"),
        ("/rag_watch start", "监控知识库", "/rag_watch start"),
        ("/mcp_list", "列出 MCP", "/mcp_list"),
        ("/read_excel <f>", "读取 Excel", "/read_excel data.xlsx"),
        ("/read_csv <f>", "读取 CSV", "/read_csv data.csv"),
        ("/build <需求>", "动态构建", "/build 生成二维码工具"),
        ("/ocr_config", "OCR 配置", "/ocr_config setup"),
    ]),
    ("系统", [
        ("/shell", "Shell 模式", "/shell"),
        ("/mode direct|cot|tot|react|plan", "思维模式", "/mode cot"),
        ("/hermes status", "Hermes 任务", "/hermes status"),
        ("/context [sub]", "上下文压缩", "/context status"),
        ("/status [json|errors]", "系统状态", "/status errors"),
        ("/usage [days]", "用量统计", "/usage 7"),
        ("/metrics [json|prom]", "运行指标", "/metrics json"),
        ("/cron_add <s> <cmd>", "定时任务", "/cron_add 300 df -h"),
        ("/gatekeeper status", "守护进程", "/gatekeeper status"),
        ("/autostart", "开机自启", "/autostart"),
        ("/queue", "查看队列", "/queue"),
        ("/tutorial", "交互教程", "/tutorial"),
        ("/help <topic>", "主题帮助", "/help agent"),
        ("/exit", "退出程序", "/exit"),
    ]),
]

HELP_GROUPS_EN: List[Tuple[str, List[Tuple[str, str, str]]]] = [
    ("Model", [
        ("/model", "Switch model", "/model 3  or  /model deepseek:deepseek-chat"),
        ("/model config", "Interactive config wizard", "/model config"),
        ("/model list", "List models", "/model list"),
        ("/model current", "Show current", "/model current"),
        ("/model default", "Reset default", "/model default"),
        ("/providers", "Manage providers", "/providers"),
        ("/key", "Set API Key", "/key sk-xxx"),
    ]),
    ("File", [
        ("/dir", "List files", "/dir"),
        ("/open <file>", "Read file", "/open README.md"),
        ("/dirs", "Mounted dirs", "/dirs"),
        ("/rmdir <idx>", "Remove mount", "/rmdir 1"),
        ("/write <file>", "Write file", '/write a.md "content"'),
        ("/append <file>", "Append", '/append a.md "more"'),
        ("/delete <file>", "Delete file", "/delete tmp.txt"),
    ]),
    ("Session", [
        ("/new", "New session", "/new"),
        ("/save <name>", "Save session", "/save proj_v1"),
        ("/load <name>", "Load session", "/load proj_v1"),
        ("/session_list", "List archives", "/session_list"),
        ("/session_load <n>", "Load archive", "/session_load 2"),
        ("/export", "Export Markdown", "/export"),
    ]),
    ("Agent", [
        ("/agent_create <n> <desc>", "Create agent", "/agent_create coder write Python"),
        ("/agent_list", "List agents", "/agent_list"),
        ("/agent_show <name>", "Show agent", "/agent_show coder"),
        ("/agent_edit <name> <type>", "Edit agent", "/agent_edit coder persona"),
        ("/agent_run <name>", "Run agent", "/agent_run coder"),
        ("/agent_forge <name>", "Forge agent", "/agent_forge coder"),
        ("/agent_model <name> [cfg]", "Bind model", "/agent_model coder deepseek:deepseek-chat"),
        ("/agent_team on|off", "Team toggle", "/agent_team on"),
        ("/master on|off|status", "Master toggle", "/master on"),
        ("@local <cmd>", "Local ops", "@local show disks"),
        ("@remote <srv>", "Remote SSH", "@remote myserver df -h"),
        ("@spider <URL>", "Web crawler", "@spider https://example.com"),
        ("@db [alias] <q>", "DB assistant", "@db mydb query users"),
        ("@RAG <q>", "Knowledge Q&A", "@RAG deployment process"),
        ("@stock <q>", "Stock quant", "@stock quote 600519"),
    ]),
    ("Mail", [
        ("/mail setup", "Mail setup", "/mail setup"),
        ("/mail inbox", "Inbox", "/mail inbox"),
        ("/mail read <id>", "Read mail", "/mail read 1"),
        ("/mail send", "Send mail", '/mail send a@b.com "Subject" "Body"'),
        ("/m365_config", "M365 config", "/m365_config setup"),
        ("/m365_inbox", "M365 inbox", "/m365_inbox"),
        ("/m365_read <id>", "M365 read", "/m365_read <message_id>"),
        ("/m365_send", "M365 send", '/m365_send a@b.com "Subject" "Body"'),
    ]),
    ("Tools", [
        ("/web <query>", "Web search", "/web Python async"),
        ("/see <img>", "Image analysis", "/see photo.jpg"),
        ("/rag_dir <dir>", "Set RAG dir", "/rag_dir ./docs"),
        ("/rag_sync", "Sync RAG", "/rag_sync"),
        ("/rag_watch start", "Watch RAG", "/rag_watch start"),
        ("/mcp_list", "List MCP", "/mcp_list"),
        ("/read_excel <f>", "Read Excel", "/read_excel data.xlsx"),
        ("/read_csv <f>", "Read CSV", "/read_csv data.csv"),
        ("/build <req>", "Dynamic build", "/build generate qr tool"),
        ("/ocr_config", "OCR config", "/ocr_config setup"),
    ]),
    ("System", [
        ("/shell", "Shell mode", "/shell"),
        ("/mode direct|cot|tot|react|plan", "Thinking mode", "/mode cot"),
        ("/hermes status", "Hermes tasks", "/hermes status"),
        ("/context [sub]", "Context compress", "/context status"),
        ("/status [json|errors]", "System status", "/status errors"),
        ("/usage [days]", "Usage stats", "/usage 7"),
        ("/metrics [json|prom]", "Runtime metrics", "/metrics json"),
        ("/cron_add <s> <cmd>", "Cron task", "/cron_add 300 df -h"),
        ("/gatekeeper status", "Daemon", "/gatekeeper status"),
        ("/autostart", "Auto start", "/autostart"),
        ("/queue", "View queue", "/queue"),
        ("/tutorial", "Tutorial", "/tutorial"),
        ("/help <topic>", "Topic help", "/help agent"),
        ("/exit", "Exit", "/exit"),
    ]),
]
