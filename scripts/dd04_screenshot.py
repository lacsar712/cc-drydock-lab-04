#!/usr/bin/env python3
"""dd04_screenshot — 可选的浏览器分列截图增强证据.

环境无预置浏览器；本脚本在 playwright + chromium 可用时，对巡检服务
（默认 12923，巡检后恒岳已落闸态）拍摄：
  - screenshot_seaworth_dispatcher_full.png  适航页整页（dispatcher 写席）
  - screenshot_formal_track.png              正式独占轨面板（含恒岳证卡）
  - screenshot_shadow_track.png              草案影轨面板（终态禁用+拒因）
  - screenshot_seaworth_observer.png         observer 只读视角（行内按钮置灰）
  - screenshot_ships_formal_column.png      船名册正式证列

浏览器/系统库不可用时写 screenshot_status.json 记录原因并以 0 退出
（分列文本帧 screen_split_dd04.txt/json/html 已是规定的主证据）。
"""
from __future__ import annotations

import json
import sys
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "artifacts" / "dd04"
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:12923"


def main() -> int:
    status: dict = {"bone": "drydock-04-正式签发作废草案闸", "base_url": BASE,
                    "ran_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "shots": []}
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001
        status["ok"] = False
        status["error"] = f"playwright 不可用: {type(exc).__name__}: {exc}"
        (ART / "screenshot_status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2),
                                                    encoding="utf-8")
        print(status["error"])
        return 0

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
            # ---- dispatcher 视角 ----
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000},
                                       locale="zh-CN", device_scale_factor=1)
            page = ctx.new_page()
            page.goto(BASE + "/login", wait_until="networkidle", timeout=30000)
            page.fill('input[name="username"]', "dispatcher")
            page.fill('input[name="password"]', "drydock")
            page.click('button[type="submit"]')
            page.wait_for_url("**/ships", timeout=15000)
            page.goto(BASE + "/seaworth-cert", wait_until="networkidle", timeout=30000)
            page.wait_for_selector("#formal-table table", timeout=15000)
            page.wait_for_selector(".cert-card-formal", timeout=15000)
            page.wait_for_selector("#draft-table table", timeout=15000)
            # 等闸态条与恒岳卡片文本稳定。
            page.wait_for_function(
                "() => document.getElementById('gate-strip') && "
                "document.getElementById('gate-strip').textContent.indexOf('misclassified') >= 0 || "
                "document.getElementById('gate-strip').textContent.indexOf('影子误标') >= 0",
                timeout=10000,
            )
            page.wait_for_timeout(800)
            full = ART / "screenshot_seaworth_dispatcher_full.png"
            page.screenshot(path=str(full), full_page=True)
            status["shots"].append({"name": full.name, "path": str(full), "bytes": full.stat().st_size})

            formal_sec = page.locator("section:has(#formal-table)").first
            fshot = ART / "screenshot_formal_track.png"
            formal_sec.screenshot(path=str(fshot))
            status["shots"].append({"name": fshot.name, "path": str(fshot), "bytes": fshot.stat().st_size})

            shadow_sec = page.locator("section:has(#draft-table)").first
            sshot = ART / "screenshot_shadow_track.png"
            shadow_sec.screenshot(path=str(sshot))
            status["shots"].append({"name": sshot.name, "path": str(sshot), "bytes": sshot.stat().st_size})

            # 页面内运行时错误采集（证明新 JS 在真实浏览器引擎无异常）。
            page_errors = []
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.reload(wait_until="networkidle")
            page.wait_for_selector(".cert-card-formal", timeout=15000)
            page.wait_for_timeout(600)
            status["dispatcher_page_errors"] = page_errors

            # ---- 船名册正式证列 ----
            page.goto(BASE + "/ships", wait_until="networkidle", timeout=30000)
            page.wait_for_selector("#data-table table", timeout=15000)
            page.wait_for_function(
                "() => Array.from(document.querySelectorAll('#data-table td .mono-cell')).some(n => n.textContent.indexOf('SWC-2026-044-FM') >= 0)",
                timeout=10000)
            page.wait_for_timeout(400)
            ships_shot = ART / "screenshot_ships_formal_column.png"
            page.screenshot(path=str(ships_shot), full_page=True)
            status["shots"].append({"name": ships_shot.name, "path": str(ships_shot),
                                   "bytes": ships_shot.stat().st_size})
            ctx.close()

            # ---- observer 只读视角（新上下文登录） ----
            obs_ctx = browser.new_context(viewport={"width": 1440, "height": 1100}, locale="zh-CN")
            opage = obs_ctx.new_page()
            obs_errors = []
            opage.on("pageerror", lambda e: obs_errors.append(str(e)))
            opage.goto(BASE + "/login", wait_until="networkidle", timeout=30000)
            opage.fill('input[name="username"]', "observer")
            opage.fill('input[name="password"]', "drydock")
            opage.click('button[type="submit"]')
            opage.wait_for_url("**/ships", timeout=15000)
            opage.goto(BASE + "/seaworth-cert", wait_until="networkidle", timeout=30000)
            opage.wait_for_selector("#draft-table table", timeout=15000)
            # 角色刷新后：活动草案行的输入框/按钮必须被置灰。
            try:
                opage.wait_for_selector("#draft-table input.issue-no-input[disabled]", timeout=8000)
                observer_buttons_disabled = True
            except Exception:  # noqa: BLE001
                observer_buttons_disabled = False
            opage.wait_for_timeout(500)
            oshot = ART / "screenshot_seaworth_observer.png"
            opage.screenshot(path=str(oshot), full_page=True)
            status["shots"].append({"name": oshot.name, "path": str(oshot), "bytes": oshot.stat().st_size})
            status["observer_active_row_controls_disabled"] = observer_buttons_disabled
            status["observer_page_errors"] = obs_errors
            obs_ctx.close()
            browser.close()

        status["ok"] = True
        print("SCREENSHOT_DD04 OK")
        for shot in status["shots"]:
            print(f"  {shot['name']} ({shot['bytes']} bytes)")
        print("  dispatcher_page_errors:", status.get("dispatcher_page_errors"))
        print("  observer_page_errors:", status.get("observer_page_errors"),
              "controls_disabled=", status.get("observer_active_row_controls_disabled"))
    except Exception as exc:  # noqa: BLE001
        status["ok"] = False
        status["error"] = f"{type(exc).__name__}: {exc}"
        status["traceback"] = traceback.format_exc()[-2000:]
        print("SCREENSHOT_DD04 UNAVAILABLE:", status["error"])
        print(status["traceback"])
    (ART / "screenshot_status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2),
                                                encoding="utf-8")
    return 0 if status.get("ok") else 0  # 截图为增强证据，失败不改变主验收结论


if __name__ == "__main__":
    sys.exit(main())
