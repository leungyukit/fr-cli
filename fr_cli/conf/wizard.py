"""
配置向导引擎
当用户首次使用需配置的功能时，通过交互式向导引导配置并保存。
"""
from fr_cli.conf.config import save_config
from fr_cli.security.interactive import ask_choice
from fr_cli.ui.ui import CYAN, GREEN, YELLOW, RED, DIM, RESET


def _prompt(text, default=""):
    """带默认值的输入提示（自由文本输入 —— 不是选项选择，仍用 input()）"""
    if default:
        val = input(f"{CYAN}{text} [{default}]: {RESET}").strip()
        return val if val else default
    return input(f"{CYAN}{text}: {RESET}").strip()


def _confirm(text, default_yes=True, lang="zh"):
    """是/否确认 —— 统一走方向键选择器（v2.8.15）。

    此前是裸 ``input()`` 敲 Y/N；项目已统一为"只留方向键"，交互由
    ``security.interactive.ask_choice`` 负责分流（主线程 / 后台线程 / 非交互）。
    """
    choices = [
        ("y", "是" if lang == "zh" else "Yes"),
        ("n", "否" if lang == "zh" else "No"),
    ]
    value = ask_choice(text, choices, lang=lang, default_index=0 if default_yes else 1)
    return value == "y"


# ── 邮件服务商预设 ──
#
# ⚠️ 键是**有意义的 id**，不是编号 —— 选项值会直接显示在选择器里
# （"❯ 1 QQ邮箱" 会让用户以为可以敲数字），而项目已统一为"只留方向键"。
MAIL_PRESETS = {
    "qq": {"name": "QQ邮箱 / Foxmail", "imap": "imap.qq.com", "smtp": "smtp.qq.com"},
    "163": {"name": "163邮箱", "imap": "imap.163.com", "smtp": "smtp.163.com"},
    "gmail": {"name": "Gmail", "imap": "imap.gmail.com", "smtp": "smtp.gmail.com"},
    "outlook": {"name": "Outlook", "imap": "outlook.office365.com", "smtp": "smtp.office365.com"},
    "aliyun": {"name": "阿里云邮箱", "imap": "imap.aliyun.com", "smtp": "smtp.aliyun.com"},
}


def mail_wizard(cfg, lang="zh"):
    """
    邮件配置交互向导
    :param cfg: 当前配置字典（会被修改）
    :param lang: 语言
    :return: (success: bool, updated_cfg: dict)
    """
    uf = lang == "zh"
    print(f"\n{YELLOW}{'[!] 邮件功能尚未配置' if uf else '[!] Mail not configured'}{RESET}")
    if not _confirm("启动配置向导?" if uf else "Launch setup wizard?", lang=lang):
        return False, cfg

    # v2.8.15：编号选择 → 统一方向键选择器（选项值是有意义的 id，不是编号）
    choices = [(k, v["name"]) for k, v in MAIL_PRESETS.items()]
    choices.append(("custom", "自定义" if uf else "Custom"))
    choice = ask_choice(
        "选择邮箱服务商:" if uf else "Select mail provider:",
        choices,
        lang=lang,
        default_index=0,
    )
    if choice is None:
        print(f"{DIM}{'已取消。' if uf else 'Cancelled.'}{RESET}")
        return False, cfg
    if choice in MAIL_PRESETS:
        preset = MAIL_PRESETS[choice]
        imap_server = preset["imap"]
        smtp_server = preset["smtp"]
        print(f"{DIM}  IMAP: {imap_server} | SMTP: {smtp_server}{RESET}")
    else:
        imap_server = _prompt("IMAP 服务器" if uf else "IMAP server")
        smtp_server = _prompt("SMTP 服务器" if uf else "SMTP server")

    import getpass
    email = _prompt("邮箱地址" if uf else "Email address")
    password = getpass.getpass(f"{CYAN}{'授权码/密码' if uf else 'Auth code / password'}: {RESET}")

    if not email or not password:
        print(f"{RED}{'[x] 邮箱和密码不能为空' if uf else '[x] Email and password required'}{RESET}")
        return False, cfg

    # 保存配置
    cfg["mail"] = {
        "imap_server": imap_server,
        "smtp_server": smtp_server,
        "email": email,
        "password": password,
    }
    save_config(cfg)

    # 尝试验证连接
    print(f"\n{CYAN}{'正在测试连接...' if uf else 'Testing connection...'}{RESET}")
    try:
        from fr_cli.weapon.mail import MailClient
        client = MailClient(cfg["mail"])
        if client.connected:
            print(f"{GREEN}{'[OK] 配置已保存并验证通过！' if uf else '[OK] Config saved and verified!'}{RESET}")
        else:
            print(f"{YELLOW}{'[!] 配置已保存，但模块加载失败' if uf else '[!] Config saved but module load failed'}{RESET}")
    except Exception as e:
        print(f"{YELLOW}{'[!] 配置已保存，验证出错:' if uf else '[!] Config saved, verify error:'} {e}{RESET}")

    return True, cfg


# ── 云盘类型预设 ──
DISK_PRESETS = {
    "aliyundrive": {"name": "阿里云盘", "type": "aliyundrive"},
    "baidu": {"name": "百度网盘", "type": "baidu"},
    "onedrive": {"name": "OneDrive", "type": "onedrive"},
}


def disk_wizard(cfg, lang="zh"):
    """
    云盘配置交互向导
    :param cfg: 当前配置字典（会被修改）
    :param lang: 语言
    :return: (success: bool, updated_cfg: dict)
    """
    uf = lang == "zh"
    print(f"\n{YELLOW}{'[!] 云盘功能尚未配置' if uf else '[!] Cloud disk not configured'}{RESET}")
    if not _confirm("启动配置向导?" if uf else "Launch setup wizard?", lang=lang):
        return False, cfg

    # v2.8.15：编号选择 → 统一方向键选择器（选项值是有意义的 id，不是编号）
    choices = [(k, v["name"]) for k, v in DISK_PRESETS.items()]
    choice = ask_choice(
        "选择云盘类型:" if uf else "Select cloud type:",
        choices,
        lang=lang,
        default_index=0,
    )
    if choice is None or choice not in DISK_PRESETS:
        print(f"{RED}{'[x] 无效选择' if uf else '[x] Invalid choice'}{RESET}")
        return False, cfg
    disk_type = DISK_PRESETS[choice]["type"]

    # 阿里云盘配置（扫码登录）
    if disk_type == "aliyundrive":
        try:
            from aligo import Aligo
        except ImportError:
            print(f"{RED}{'[x] 请先安装 aligo: pip install aligo' if uf else '[x] Please install aligo: pip install aligo'}{RESET}")
            return False, cfg

        print(f"\n{DIM}{'正在初始化阿里云盘登录...' if uf else 'Initializing Aliyun Drive login...'}{RESET}")
        try:
            # 尝试使用已有 refresh_token 登录
            old_disk = cfg.get("disk", {})
            refresh_token = old_disk.get("refresh_token") if old_disk.get("type") == "aliyundrive" else None
            name = old_disk.get("name", "fr-cli")

            if refresh_token:
                ali = Aligo(name=name, refresh_token=refresh_token)
                print(f"{GREEN}{'[OK] 已使用缓存令牌登录成功' if uf else '[OK] Logged in with cached token'}{RESET}")
            else:
                print(f"{YELLOW}{'请使用阿里云盘 App 扫描二维码完成登录' if uf else 'Please scan QR code with Aliyun Drive App'}{RESET}")
                ali = Aligo(name=name)
                print(f"{GREEN}{'[OK] 登录成功' if uf else '[OK] Login successful'}{RESET}")

            # 保存配置
            disk_cfg = {
                "type": "aliyundrive",
                "name": name,
            }
            # 尝试提取 refresh_token 以便后续免扫码登录
            try:
                disk_cfg["refresh_token"] = ali.refresh_token
            except AttributeError:
                pass

            cfg["disk"] = disk_cfg
        except Exception as e:
            print(f"{RED}{'[x] 登录失败:' if uf else '[x] Login failed:'} {e}{RESET}")
            return False, cfg
    else:
        print(f"{YELLOW}{'[!] 当前仅支持阿里云盘，其他类型敬请期待' if uf else '[!] Only Aliyun Drive is currently supported'}{RESET}")
        return False, cfg

    save_config(cfg)
    print(f"{GREEN}{'[OK] 云盘配置已保存！' if uf else '[OK] Cloud disk config saved!'}{RESET}")
    return True, cfg


