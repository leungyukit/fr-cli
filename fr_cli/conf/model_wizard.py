"""
模型配置向导 —— 6 步交互式配置

步骤:
  a. 选择模型供应商
  b. 选择兼容模式 (Anthropic / OpenAI)
  c. 选择该提供商可提供的模型
  d. 设置 baseUrl
  e. 设置 API Key
  f. 确认是否将这个模型设置为默认使用的模型
     → 是:设为 default_provider
     → 否:设为 backup_provider(若已有 backup 则覆盖)

兼容模式含义:
  - openai → OpenAI 兼容协议(默认)
  - anthropic → Anthropic Messages 协议
  - zhipu → 智谱原生 SDK(只对 zhipu/zhipu-coding 可选)

特殊模式:
  - mode="setup"   : 首次配置向导,完整 6 步
  - mode="add"     : 添加/重配一个新 provider,完整 6 步
  - mode="switch"  : 仅切换默认 provider/model,跳过 d/e(已有 key 复用)
"""
import getpass

from fr_cli.conf.config import save_config
from fr_cli.core.llm import list_providers, get_provider_info
from fr_cli.security.interactive import ask_choice
from fr_cli.ui.ui import CYAN, RED, YELLOW, GREEN, DIM, RESET, get_display_width


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _pad(text: str, width: int) -> str:
    """按显示宽度右补齐 —— 中文/emoji 占 2 列,str.ljust 按代码点补齐会错位"""
    return text + " " * max(width - get_display_width(text), 0)


def _box(title, lines, width=58):
    """打印带边框的小标题块

    框规格:总宽 = width + 2(左右框线各 1),边框 ╔ + ═×width + ╗,
    标题/正文按显示宽度补齐到 width(中文占 2 列)。
    """
    inner = width
    print()
    print(f"{CYAN}╔{'═' * width}╗{RESET}")
    title_pad = max(inner - get_display_width(title), 0)
    print(f"{CYAN}║{RESET}{title}{' ' * title_pad}{CYAN}║{RESET}")
    print(f"{CYAN}╠{'═' * width}╣{RESET}")
    for line in lines:
        text = line
        plain_w = get_display_width(text)
        pad = max(inner - plain_w, 0)
        print(f"{CYAN}║{RESET}{text}{' ' * pad}{CYAN}║{RESET}")
    print(f"{CYAN}╚{'═' * width}╝{RESET}")


def _prompt(label, default=""):
    """带默认值的输入提示"""
    if default:
        val = input(f"{CYAN}{label} [{default}]: {RESET}").strip()
        return val if val else default
    return input(f"{CYAN}{label}: {RESET}").strip()


def _confirm(text, default=True):
    """是/否确认 —— 统一走方向键选择器（v2.8.15）"""
    choices = [("y", "是"), ("n", "否")]
    value = ask_choice(text, choices, default_index=0 if default else 1)
    return value == "y"


def _choose_from_list(prompt, items, *, allow_back=True, allow_custom=False):
    """从列表中选择一项,返回 (idx or "custom", label)

    items: list of (id, label) or list of dict{id, label}

    v2.8.15:改为**统一方向键选择**（此前是裸 input() 敲编号/字母）：
      - ↑↓ 移动 + Enter 确认 → 选中对应项(返回它的下标)
      - Esc / Ctrl+C / Ctrl+D → 取消(返回 None)
      - allow_custom=True 时列表末尾追加「自定义输入」项 → 返回 "custom"

    ⚠️ 选项的**值**用条目自己的 id（模型名/供应商 id），**不用序号** ——
    值会直接显示在选择器里（"❯ 1 gpt-4o" 会让用户以为可以敲数字），
    而项目已统一为"只留方向键"。
    """
    entries = []          # (value, label, index)
    used = {"custom"}     # 「自定义」是保留值，条目不能撞上
    for i, it in enumerate(items):
        if isinstance(it, dict):
            label = it.get("name") or it.get("id") or f"#{i + 1}"
            raw = it.get("id") or it.get("name") or ""
        elif isinstance(it, (list, tuple)) and it:
            label = it[1] if len(it) > 1 else it[0]
            raw = it[0]
        else:
            label = str(it)
            raw = str(it)
        value = str(raw).strip() or f"#{i + 1}"
        while value in used:      # 值必须唯一 —— 否则回查下标会串
            value = f"{value}#{i + 1}"
        used.add(value)
        entries.append((value, str(label), i))

    choices = [(v, l) for v, l, _i in entries]
    if allow_custom:
        choices.append(("custom", "自定义输入"))

    value = ask_choice(prompt, choices, default_index=0)
    if value is None:
        print(f"{DIM}已取消。{RESET}")
        return None
    if value == "custom":
        return "custom"
    for v, _label, idx in entries:
        if v == value:
            return idx
    print(f"{RED}[x] 无效选择{RESET}")
    return None


# ---------------------------------------------------------------------------
# 6 步向导主流程
# ---------------------------------------------------------------------------

def run_model_wizard(cfg: dict, *, mode: str = "setup", preset_provider: str = None) -> dict:
    """运行模型配置向导(原地修改 cfg,完成后自动持久化)。

    Args:
        cfg: 当前配置字典(会被原地修改并保存)
        mode: setup(完整 6 步) / add(添加) / switch(只切 model)
        preset_provider: 跳过 a 步,直接锁定到指定 provider(供内部调用)

    Returns:
        更新后的 cfg(并已 save_config)
    """
    providers = list_providers()
    if not providers:
        print(f"{RED}[x] 没有可用的模型提供商,请检查 default_models.yaml{RESET}")
        return cfg

    # =================================================================
    # a. 选择供应商
    # =================================================================
    if preset_provider:
        provider_id = preset_provider
        info = get_provider_info(provider_id)
        if not info:
            print(f"{RED}[x] 无效的 provider: {provider_id}{RESET}")
            return cfg
        print(f"\n{CYAN}当前供应商: {info['name']} ({provider_id}){RESET}")
    else:
        _box(
            "步骤 a/6  ·  选择模型供应商",
            [
                f"{DIM}↑↓ 选择，Enter 确认（Esc 取消）{RESET}",
                "",
            ],
        )
        # 列出来源:已配置的优先
        # ⚠️ **不打印编号** —— 交互已经是"方向键 + Enter"，摆一列 [1][2][3]
        # 等于在暗示"还能敲编号"，两套机制并存只会让用户猜。
        providers_cfg = cfg.setdefault("providers", {})
        for p in providers:
            info = get_provider_info(p["id"])
            default_model = (info.get("default_model") or "?") if info else "?"
            marker = f"{GREEN}✓{RESET}" if p["id"] in providers_cfg else f"{DIM}·{RESET}"
            compat = (info.get("compat") or "?") if info else "?"
            print(f"  {marker} {p['id']:<22} {DIM}{_pad(p['name'], 14)} 默认:{default_model:<24} compat:{compat}{RESET}")

        idx = _choose_from_list("选择供应商", providers, allow_back=False)
        if idx is None:
            print(f"{DIM}已取消。{RESET}")
            return cfg
        provider_id = providers[idx]["id"]
        info = get_provider_info(provider_id)

    # =================================================================
    # b. 选择兼容模式 (Anthropic / OpenAI)
    # =================================================================
    default_compat = (info or {}).get("compat", "openai")

    # 直接通过 compat 字段判断 zhipu 原生客户端(避免运行时还没 import 客户端类)
    if default_compat == "zhipu":
        compat = "zhipu"
        print(f"\n{DIM}步骤 b: 供应商 {provider_id} 使用原生 SDK ({default_compat}),跳过兼容模式选择{RESET}")
    else:
        _box(
            "步骤 b/6  ·  选择兼容模式",
            [
                f"{DIM}fr-cli 支持 OpenAI / Anthropic 两种主流协议{RESET}",
                f"{DIM}多数厂商走 OpenAI 兼容(默认);部分厂商走 Anthropic 协议{RESET}",
                "",
            ],
        )
        # v2.8.15:统一方向键选择（此前是敲 1/2）
        compat_choice = ask_choice(
            "选择接口类型",
            [
                ("openai", "OpenAI 兼容（推荐，适用于大多数厂商）"),
                ("anthropic", "Anthropic（Claude/Kimi Anthropic 兼容端点）"),
            ],
            default_index=0 if default_compat == "openai" else 1,
        )
        if compat_choice is None:
            print(f"{DIM}已取消。{RESET}")
            return cfg
        compat = compat_choice

    # =================================================================
    # c. 选择模型
    # =================================================================
    models = (info or {}).get("models") or [(info or {}).get("default_model")]
    models = [m for m in models if m]
    default_model = (info or {}).get("default_model") or (models[0] if models else "")

    _box(
        "步骤 c/6  ·  选择模型",
        [
            f"{DIM}↑↓ 选择，Enter 确认（末项可自定义模型名）{RESET}",
            "",
        ],
    )
    if models:
        for m in models:
            marker = f" {YELLOW}★ 默认{RESET}" if m == default_model else ""
            # ⚠️ **不打印编号** —— 交互已经是"方向键 + Enter"，编号会诱导
            # 用户去敲数字（两套机制并存只会让用户猜）。
            print(f"  {m}{marker}")
    print(f"  {DIM}末项：自定义输入模型名{RESET}")

    idx = _choose_from_list("选择模型", models, allow_back=False, allow_custom=True)
    if idx is None:
        print(f"{DIM}已取消。{RESET}")
        return cfg
    if idx == "custom":
        target_model = _prompt("输入模型名", default_model)
        if not target_model:
            target_model = default_model
    else:
        target_model = models[idx]

    # =================================================================
    # d. 设置 baseUrl
    # =================================================================
    print()
    print(f"{CYAN}步骤 d/6  ·  设置 baseUrl{RESET}")
    providers_cfg = cfg.setdefault("providers", {})
    pcfg = providers_cfg.setdefault(provider_id, {})
    default_base_url = pcfg.get("base_url") or (info or {}).get("base_url") or ""
    if default_base_url:
        print(f"{DIM}  当前默认值: {default_base_url}{RESET}")
    raw = _prompt("baseUrl(回车使用默认,输入 none 表示空)", default_base_url)
    base_url = "" if raw.lower() in ("none", "空") else raw

    # =================================================================
    # e. 设置 API Key
    # =================================================================
    print()
    print(f"{CYAN}步骤 e/6  ·  设置 API Key{RESET}")
    env_key_name = (info or {}).get("env_key", "")
    if env_key_name:
        print(f"{DIM}  提示: 可通过环境变量 {env_key_name} 传入{RESET}")
    existing_key = pcfg.get("key") or cfg.get("key", "")
    if existing_key:
        masked = existing_key[:4] + "****" + existing_key[-4:] if len(existing_key) > 8 else "****"
        print(f"{DIM}  已有 key: {masked}(回车保留,或粘贴新 key){RESET}")
        try:
            raw = input(f"{CYAN}API Key(回车保留): {RESET}").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{DIM}已取消。{RESET}")
            return cfg
        if raw:
            api_key = raw
        else:
            api_key = existing_key
    else:
        try:
            api_key = getpass.getpass(f"{CYAN}API Key(隐藏显示): {RESET}").strip()
        except (EOFError, KeyboardInterrupt):
            print(f"\n{DIM}已取消。{RESET}")
            return cfg
        if not api_key and env_key_name:
            # 尝试从环境变量读取
            import os
            api_key = os.environ.get(env_key_name, "")
            if api_key:
                print(f"{GREEN}[OK] 已从环境变量 {env_key_name} 读取{RESET}")
    if not api_key:
        print(f"{RED}[x] API Key 不能为空{RESET}")
        return cfg

    # =================================================================
    # f. 确认是否设为默认模型
    # =================================================================
    print()
    print(f"{CYAN}步骤 f/6  ·  设置 default / backup{RESET}")
    existing_default = cfg.get("default_provider", "")
    existing_backup = cfg.get("backup_provider", "")
    print(f"{DIM}  当前 default: {existing_default or '(未设置)'}{RESET}")
    print(f"{DIM}  当前 backup:  {existing_backup or '(未设置)'}{RESET}")

    # 应用配置
    pcfg["key"] = api_key
    pcfg["model"] = target_model
    pcfg["compat"] = compat  # 记录用户选择的 compat(便于排查)
    if base_url:
        pcfg["base_url"] = base_url
    elif "base_url" in pcfg:
        # 用户输入 none → 清空,使用 provider 默认
        del pcfg["base_url"]

    cfg["providers"] = providers_cfg

    if mode == "switch":
        # switch 模式只切当前 model 不重写 default
        cfg["provider"] = provider_id
        cfg["model"] = target_model
    else:
        # setup / add:询问用户
        if not existing_default:
            # 首次配置:必须设为 default
            cfg["default_provider"] = provider_id
            cfg["provider"] = provider_id
            cfg["model"] = target_model
            print(f"{GREEN}[OK] 已设为默认模型: [{provider_id}] {target_model}{RESET}")
        else:
            # 已有 default,询问是否覆盖
            print()
            # v2.8.15:统一方向键选择（此前是敲 1/2/3）
            # 选项值用**有意义的 id**，不用编号 —— 编号会显示在选择器里，
            # 让用户以为还能敲数字（项目已统一为"只留方向键"）。
            pick = ask_choice(
                "设为 default / backup / 仅保存？",
                [
                    ("default", f"设为 default（覆盖当前 default={existing_default}）"),
                    ("backup", f"设为 backup（覆盖当前 backup={existing_backup or '(空)'}）"),
                    ("keep", "仅保存配置,不修改 default/backup"),
                ],
                default_index=1,
            )
            if pick == "default":
                cfg["default_provider"] = provider_id
                cfg["provider"] = provider_id
                cfg["model"] = target_model
                print(f"{GREEN}[OK] 已设为默认模型: [{provider_id}] {target_model}{RESET}")
            elif pick == "keep":
                print(f"{DIM}已保存配置,不修改 default/backup{RESET}")
            elif pick == "backup":
                cfg["backup_provider"] = provider_id
                print(f"{GREEN}[OK] 已设为备用模型: [{provider_id}] {target_model}{RESET}")
            else:
                print(f"{DIM}已取消。{RESET}")
                return cfg

    # 标记向导已通过(避免下次启动再次提示)
    cfg["model_wizard_skipped"] = True

    # 持久化
    if save_config(cfg):
        print(f"\n{GREEN}[OK] 配置已保存{RESET}")
    else:
        print(f"\n{RED}[x] 配置保存失败,请检查 ~/.fr_cli/config.json 权限{RESET}")

    return cfg
