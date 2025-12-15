# -*- coding: utf-8 -*-
"""
steam_trade_recommend_bot.py

功能概述（单次执行脚本，定时由外部计划任务负责）：
  - 访问 https://iflow.work/ 页面
  - 在 class 为 "grid justify-center" 的区域中查找 <b> 标签，解析其中的挂刀指数值为 cur_idx（float）
  - 预设推荐阈值 recommend_idx = 0.72
  - 当 cur_idx < recommend_idx 时，通过短信模块 sms_util 发送提醒短信

**注意：**
  - 本脚本只负责“执行一次检查”，不自带常驻定时循环。
  - 请使用 GitHub Actions / Windows 任务计划程序 / Linux crontab 等，在**北京时间每日 23:00** 调用本脚本：
      - 北京时间 23:00 = UTC 15:00（夏令时未考虑时，以当年规则为准）
"""

import os
import re
import sys
from datetime import datetime, timedelta, timezone

# === 修复模块导入路径（与 efd_mods_counter.py 保持一致） ===
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# 安全导入短信模块
try:
    from src.main.sms_util import send_recommend_idx_sms
    SMS_AVAILABLE = True
except ImportError as e:
    print(f"⚠️ 短信模块不可用（依赖缺失或路径错误）: {e}", file=sys.stderr)
    SMS_AVAILABLE = False
except Exception as e:
    print(f"⚠️ 短信模块加载失败: {e}", file=sys.stderr)
    SMS_AVAILABLE = False

# 第三方库（requirements.txt 已包含 requests）
try:
    import requests
except Exception:
    requests = None


# ========== 配置 ==========
CFG = {
    "TARGET_URL": "https://iflow.work/",
    "USER_AGENT": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/119.0 Safari/537.36",
    "TIMEOUT_SEC": 30,
    # 推荐阈值：当 cur_idx < RECOMMEND_IDX 时发送短信
    "RECOMMEND_IDX": 0.72,
}

# 北京时区
BEIJING_TZ = timezone(timedelta(hours=8))


def get_beijing_now() -> datetime:
    """获取当前北京时间（带时区信息）"""
    return datetime.now(BEIJING_TZ)


def invoke_http(url: str, timeout: int = 30, user_agent: str | None = None) -> str:
    """
    简单 HTTP GET 封装，优先使用 requests，失败时抛出异常。
    """
    ua = (
        user_agent
        or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    )
    headers = {
        "User-Agent": ua,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Connection": "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
    }

    if requests is None:
        raise RuntimeError("requests 未安装，请先通过 requirements.txt 安装依赖。")

    # 先直接请求目标站点
    resp = requests.get(url, headers=headers, timeout=timeout, allow_redirects=True)
    if resp.status_code == 403:
        # 若被拒绝访问，则尝试使用 jina.ai 代理抓取页面内容
        mirror_url = "https://r.jina.ai/http://" + re.sub(r"^https?://", "", url, flags=re.I)
        print(f"⚠️ 目标站点返回 403，尝试通过镜像抓取：{mirror_url}")
        mirror_resp = requests.get(mirror_url, headers=headers, timeout=timeout, allow_redirects=True)
        mirror_resp.raise_for_status()
        mirror_resp.encoding = mirror_resp.encoding or "utf-8"
        return mirror_resp.text

    resp.raise_for_status()
    resp.encoding = resp.encoding or "utf-8"
    return resp.text


def parse_cur_idx_from_html(html: str) -> float:
    """
    从页面 HTML 中解析挂刀指数 cur_idx：
      1. 先找到 <div class="grid justify-center"> ... </div>
      2. 在该 div 内寻找第一个 <b>...</b>，取其文本内容转为 float
    """
    # 找到目标 div 区块
    div_pattern = re.compile(
        r'<div[^>]*class=["\']([^"\']*grid[^"\']*justify-center[^"\']*)["\'][^>]*>(.*?)</div>',
        re.IGNORECASE | re.DOTALL,
    )
    div_match = div_pattern.search(html)
    if not div_match:
        raise ValueError('未在页面中找到 class="grid justify-center" 的 div 区块。')

    div_content = div_match.group(2)

    # 在 div 内寻找 <b> 标签
    b_pattern = re.compile(r"<b[^>]*>(.*?)</b>", re.IGNORECASE | re.DOTALL)
    b_match = b_pattern.search(div_content)
    if not b_match:
        raise ValueError("在 grid justify-center 区块内未找到 <b>...</b> 标签。")

    value_text = b_match.group(1)
    # 去除内部可能的标签和空白
    value_text = re.sub(r"<[^>]+>", "", value_text)
    value_text = value_text.strip()

    # 处理可能的千分位或逗号、空格
    value_text = value_text.replace(",", "").replace(" ", "")

    try:
        cur_idx = float(value_text)
    except Exception as e:
        raise ValueError(f"无法将 '{value_text}' 解析为浮点数: {e}")

    return cur_idx


def debug_print_cur_idx() -> None:
    """
    调试用：只抓取并打印当前挂刀指数，不做阈值判断与短信发送。

    用法（在项目根目录）：
      python -m src.main.steam_trade_recommend_bot_debug
    或在交互式环境中：
      from src.main.steam_trade_recommend_bot import debug_print_cur_idx
      debug_print_cur_idx()
    """
    html = invoke_http(
        CFG["TARGET_URL"],
        timeout=CFG["TIMEOUT_SEC"],
        user_agent=CFG["USER_AGENT"],
    )
    cur_idx = parse_cur_idx_from_html(html)
    now = get_beijing_now()
    print(f"⏱ 当前北京时间: {now.strftime('%Y-%m-%d %H:%M:%S')} (UTC+8)")
    print(f"📊 调试输出 - 当前挂刀指数 cur_idx = {cur_idx}")


def main() -> int:
    """
    单次执行入口：
      - 抓取当前挂刀指数 cur_idx
      - 与 recommend_idx 比较
      - 当 cur_idx < recommend_idx 时尝试发送短信
    """
    try:
        now = get_beijing_now()
        print(f"⏱ 当前北京时间: {now.strftime('%Y-%m-%d %H:%M:%S')} (UTC+8)")

        html = invoke_http(
            CFG["TARGET_URL"],
            timeout=CFG["TIMEOUT_SEC"],
            user_agent=CFG["USER_AGENT"],
        )
        cur_idx = parse_cur_idx_from_html(html)
        recommend_idx = CFG["RECOMMEND_IDX"]

        print(f"📊 当前挂刀指数 cur_idx = {cur_idx}")
        print(f"🎯 推荐阈值 recommend_idx = {recommend_idx}")

        if cur_idx < recommend_idx:
            print("⚠️ 指数低于推荐阈值，准备发送短信通知...")
            if SMS_AVAILABLE:
                try:
                    success_count, total_count = send_recommend_idx_sms(
                        cur_idx=cur_idx,
                        recommend_idx=recommend_idx,
                    )
                    if total_count == 0:
                        print("⏭️ 无有效手机号，跳过短信发送。")
                    elif success_count == total_count:
                        print(f"✅ 短信通知已成功发送至 {total_count} 个号码。")
                    else:
                        print(
                            f"⚠️ 短信部分成功：{success_count}/{total_count} 个号码接收成功。",
                            file=sys.stderr,
                        )
                except Exception as e:
                    print(f"❌ 短信发送异常: {e}", file=sys.stderr)
            else:
                print("⏭️ 短信模块未加载，仅在控制台输出提醒。")
        else:
            print("✅ 指数未低于阈值，本次不发送短信。")

        return 0
    except Exception as e:
        print(f"💥 运行失败: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())


