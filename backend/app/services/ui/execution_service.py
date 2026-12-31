"""UI 测试执行引擎服务.

REF-02: 从 ``app/api/v1/ui_test_cases.py`` 提取的 Playwright 执行逻辑，包括：
- 健壮操作辅助函数（``_robust_*``）
- 步骤组展开 ``_expand_step_groups``
- 执行引擎 ``_execute_steps_with_playwright`` / ``_execute_with_retry``
- 公共入口 ``execute_ui_case``

SEC-06: upload/download 步骤通过 ``artifact_service.resolve_artifact_path`` 解析文件路径。
"""
from __future__ import annotations

import time
from pathlib import Path

from sqlalchemy.orm import Session

from app.services.security.url_policy import build_url_policy, fetch_url_bytes
from app.services.ui.artifact_service import resolve_artifact_path


# ---------------------------------------------------------------------------
# P2-06: 失败现场数据持久化上限（避免把完整 HTML / 大截图塞进 SQLite）
# ---------------------------------------------------------------------------

MAX_DOM_SNAPSHOT_CHARS = 20 * 1024  # 单步 DOM 快照最多 20KB
MAX_PERSISTED_SCREENSHOTS = 4  # 每条记录最多持久化 4 张截图（优先失败现场）
MAX_SCREENSHOT_BYTES = 400 * 1024  # 单张截图最多 400KB
MAX_SCREENSHOT_TOTAL_BYTES = 1024 * 1024  # 单条记录截图总量上限 1MB


def truncate_dom_snapshot(html: str | None, *, max_chars: int = MAX_DOM_SNAPSHOT_CHARS) -> str | None:
    """截断 DOM 快照并脱敏，超长时附带截断标记，避免单行入库膨胀到数百 KB."""
    if html is None:
        return None
    text = str(html)
    try:
        from app.services.security.log_sanitizer import sanitize_text

        text = sanitize_text(text)
    except Exception:
        pass
    if len(text) <= max_chars:
        return text
    suffix = f"\n<!-- [DOM 快照已截断：原文 {len(text)} 字符，仅保留前 {max_chars} 字符] -->"
    keep = max(0, max_chars - len(suffix))
    return text[:keep] + suffix


def _screenshot_size_b64(b64: str) -> int:
    return int(len(b64) * 3 / 4)


def collect_persistable_screenshots(screens: list[str] | None) -> list[str]:
    """挑选可持久化的截图：上限数量与总字节，优先保留失败现场截图."""
    out: list[str] = []
    if not screens:
        return out
    total = 0
    for item in screens:
        if not isinstance(item, str) or not item:
            continue
        if len(out) >= MAX_PERSISTED_SCREENSHOTS:
            break
        size = _screenshot_size_b64(item)
        if size > MAX_SCREENSHOT_BYTES:
            continue
        if total + size > MAX_SCREENSHOT_TOTAL_BYTES:
            continue
        out.append(item)
        total += size
    return out


def sanitize_step_results(step_results: list[dict] | None) -> list[dict] | None:
    """入库前压缩步骤结果：DOM 快照截断脱敏，其它字段保持不变."""
    if not step_results:
        return step_results
    cleaned: list[dict] = []
    for raw in step_results:
        if not isinstance(raw, dict):
            cleaned.append(raw)
            continue
        step = dict(raw)
        if "dom_snapshot" in step:
            step["dom_snapshot"] = truncate_dom_snapshot(step.get("dom_snapshot"))
        cleaned.append(step)
    return cleaned


# ---------------------------------------------------------------------------
# 健壮操作辅助函数：处理元素不可见、需要滚动、选择器脆弱等情况
# ---------------------------------------------------------------------------

def _extract_text_from_desc(desc: str) -> str | None:
    """从描述中提取目标文本，用于兜底定位.

    描述格式如 "点击 订单管理" / "输入 用户名 "testuser"" → 提取 "订单管理" / "用户名"
    """
    if not desc:
        return None
    # 去掉动作前缀（点击/输入/选择/按键/导航）
    for prefix in ("点击 ", "输入 ", "选择 ", "按键 ", "导航 "):
        if desc.startswith(prefix):
            rest = desc[len(prefix):]
            # 对于 input，rest 可能是 '用户名 "testuser"'，取引号前的部分
            if '"' in rest:
                rest = rest.split('"')[0].strip()
            rest = rest.strip()
            if rest and len(rest) <= 40:
                return rest
    return None


DEFAULT_UI_STEP_TIMEOUT_MS = 3000
MIN_UI_STEP_TIMEOUT_MS = 200
MAX_UI_STEP_TIMEOUT_MS = 60000


def _resolve_step_timeout_ms(step: dict | None = None) -> int:
    """解析单步执行预算（毫秒）.

    优先级：步骤自身 ``timeout_ms``（可配置）→ 全局配置 ``UI_STEP_TIMEOUT_MS``（默认 3000）.
    用单步总预算约束所有兜底策略，避免找不到选择器时多次等待叠加到 20 秒以上。
    """
    raw = None
    if isinstance(step, dict):
        raw = step.get("timeout_ms")
    if raw is None:
        try:
            from app.config import get_settings

            raw = get_settings().UI_STEP_TIMEOUT_MS
        except Exception:
            raw = DEFAULT_UI_STEP_TIMEOUT_MS
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        value = DEFAULT_UI_STEP_TIMEOUT_MS
    return max(MIN_UI_STEP_TIMEOUT_MS, min(value, MAX_UI_STEP_TIMEOUT_MS))


class _StepBudget:
    """单步总耗时预算：所有兜底策略共享同一预算，不再各自累加超时."""

    def __init__(self, timeout_ms: int | None = None):
        raw = int(timeout_ms) if timeout_ms else DEFAULT_UI_STEP_TIMEOUT_MS
        self.timeout_ms = max(MIN_UI_STEP_TIMEOUT_MS, min(raw, MAX_UI_STEP_TIMEOUT_MS))
        self.started_at = time.monotonic()
        self.deadline = self.started_at + self.timeout_ms / 1000.0

    def remaining_ms(self) -> int:
        return max(0, int((self.deadline - time.monotonic()) * 1000))

    def expired(self) -> bool:
        return self.remaining_ms() <= 0

    def slice_ms(self, fraction: float, cap_ms: int | None = None) -> int:
        remaining = self.remaining_ms()
        if remaining <= 0:
            return 0
        value = max(1, min(remaining, int(self.timeout_ms * fraction)))
        if cap_ms is not None:
            value = min(value, cap_ms)
        return max(1, value)


def _action_failure_message(
    action_label: str, selector: str, budget: _StepBudget, desc: str = ""
) -> str:
    target = f'选择器 "{selector}"' if selector else "目标元素"
    message = f"{action_label}失败: {target} 在 {budget.timeout_ms}ms 内未找到或不可操作"
    if desc:
        message += f"（步骤描述: {desc}）"
    return message


def _robust_click(page, selector: str, desc: str = "", *, timeout_ms: int | None = None) -> None:
    """健壮点击：在单步预算内依次尝试普通点击 / 滚动点击 / 强制点击 / 文本兜底 / JS 点击."""
    budget = _StepBudget(timeout_ms)

    # 第一次尝试：普通点击（只占用部分预算，给后续兜底留时间）
    first_ms = budget.slice_ms(0.35)
    if first_ms:
        try:
            page.click(selector, timeout=first_ms)
            return
        except Exception:
            pass

    # 第二次尝试：滚动到可视区域后点击
    if not budget.expired():
        try:
            locator = page.locator(selector).first
            scroll_ms = budget.slice_ms(0.15, 600)
            if scroll_ms:
                locator.scroll_into_view_if_needed(timeout=scroll_ms)
            click_ms = budget.slice_ms(0.25)
            if click_ms:
                locator.click(timeout=click_ms)
            return
        except Exception:
            pass

    # 第三次尝试：强制点击（忽略可见性检查）
    if not budget.expired():
        try:
            force_ms = budget.slice_ms(0.2)
            if force_ms:
                page.click(selector, force=True, timeout=force_ms)
            return
        except Exception:
            pass

    # 第四次尝试：基于描述文本兜底定位（force=True 忽略可见性）
    text = _extract_text_from_desc(desc)
    if text and not budget.expired():
        for idx in range(3):
            text_ms = budget.slice_ms(0.1)
            if not text_ms:
                break
            try:
                if idx == 0:
                    locator = page.locator(f"text={text}").first
                elif idx == 1:
                    locator = page.get_by_text(text, exact=False).first
                else:
                    js_selector = (
                        f"span:has-text('{text}'), a:has-text('{text}'), "
                        f"div:has-text('{text}'), li:has-text('{text}'), "
                        f"button:has-text('{text}')"
                    )
                    locator = page.locator(js_selector).first
                locator.click(force=True, timeout=text_ms)
                return
            except Exception:
                continue

    # 第五次尝试：JavaScript 直接 dispatch click 事件（终极兜底）
    if not budget.expired():
        try:
            clicked = page.evaluate(
                """(sel) => {
                    const el = document.querySelector(sel);
                    if (el) {
                        el.scrollIntoView();
                        el.click();
                        return true;
                    }
                    return false;
                }""",
                selector,
            )
            if clicked is True:
                return
        except Exception:
            pass

    # JS + 文本兜底
    if text and not budget.expired():
        try:
            clicked = page.evaluate(
                """(txt) => {
                    const elements = document.querySelectorAll('span, a, div, li, button');
                    for (const el of elements) {
                        if (el.textContent && el.textContent.trim() === txt) {
                            el.scrollIntoView();
                            el.click();
                            return true;
                        }
                    }
                    return false;
                }""",
                text,
            )
            if clicked is True:
                return
        except Exception:
            pass

    raise RuntimeError(_action_failure_message("点击", selector, budget, desc))


def _robust_input(page, selector: str, value: str, desc: str = "", *, timeout_ms: int | None = None) -> None:
    """健壮输入：普通 fill → 滚动后 fill → 强制聚焦输入 → 文本兜底定位（共享单步预算）."""
    budget = _StepBudget(timeout_ms)

    first_ms = budget.slice_ms(0.35)
    if first_ms:
        try:
            page.fill(selector, value, timeout=first_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            locator = page.locator(selector).first
            scroll_ms = budget.slice_ms(0.15, 600)
            if scroll_ms:
                locator.scroll_into_view_if_needed(timeout=scroll_ms)
            fill_ms = budget.slice_ms(0.25)
            if fill_ms:
                locator.fill(value, timeout=fill_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            focus_ms = budget.slice_ms(0.2)
            if focus_ms:
                page.click(selector, force=True, timeout=focus_ms)
                page.keyboard.type(value)
            return
        except Exception:
            pass

    text = _extract_text_from_desc(desc)
    if text and not budget.expired():
        try:
            scroll_ms = budget.slice_ms(0.1, 400)
            if scroll_ms:
                text_locator = page.locator(f"text={text}").first
                text_locator.scroll_into_view_if_needed(timeout=scroll_ms)
                input_ms = budget.slice_ms(0.1)
                if input_ms:
                    input_locator = text_locator.locator(
                        "xpath=following::input[1] | preceding::input[1]"
                    ).first
                    input_locator.fill(value, timeout=input_ms)
                return
        except Exception:
            pass

    raise RuntimeError(_action_failure_message("输入", selector, budget, desc))


def _robust_select(page, selector: str, value: str, desc: str = "", *, timeout_ms: int | None = None) -> None:
    """健壮下拉选择：普通选择 → 滚动后选择 → 强制展开按文本选择（共享单步预算）."""
    budget = _StepBudget(timeout_ms)

    first_ms = budget.slice_ms(0.35)
    if first_ms:
        try:
            page.select_option(selector, value, timeout=first_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            locator = page.locator(selector).first
            scroll_ms = budget.slice_ms(0.15, 600)
            if scroll_ms:
                locator.scroll_into_view_if_needed(timeout=scroll_ms)
            select_ms = budget.slice_ms(0.25)
            if select_ms:
                locator.select_option(value, timeout=select_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            open_ms = budget.slice_ms(0.15)
            if open_ms:
                page.click(selector, force=True, timeout=open_ms)
                page.wait_for_timeout(min(300, budget.remaining_ms()))
                option_ms = budget.slice_ms(0.2)
                if option_ms:
                    option_locator = page.locator(
                        f"option[value='{value}'], li:has-text('{value}')"
                    ).first
                    option_locator.click(timeout=option_ms)
                return
        except Exception:
            pass

    raise RuntimeError(_action_failure_message("选择", selector, budget, desc))


def _robust_press(page, selector: str, key: str, desc: str = "", *, timeout_ms: int | None = None) -> None:
    """健壮按键：普通按键 → 滚动后按键 → 强制聚焦后按键（共享单步预算）."""
    budget = _StepBudget(timeout_ms)

    first_ms = budget.slice_ms(0.35)
    if first_ms:
        try:
            page.press(selector, key, timeout=first_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            locator = page.locator(selector).first
            scroll_ms = budget.slice_ms(0.15, 600)
            if scroll_ms:
                locator.scroll_into_view_if_needed(timeout=scroll_ms)
            press_ms = budget.slice_ms(0.25)
            if press_ms:
                locator.press(key, timeout=press_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            focus_ms = budget.slice_ms(0.2)
            if focus_ms:
                page.focus(selector, timeout=focus_ms)
                page.keyboard.press(key)
            return
        except Exception:
            pass

    raise RuntimeError(_action_failure_message("按键", selector, budget, desc))


def _robust_hover(page, selector: str, desc: str = "", *, timeout_ms: int | None = None) -> None:
    """健壮悬停：普通悬停 → 滚动悬停 → 强制悬停 → JS dispatch（共享单步预算）."""
    budget = _StepBudget(timeout_ms)

    first_ms = budget.slice_ms(0.35)
    if first_ms:
        try:
            page.hover(selector, timeout=first_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            locator = page.locator(selector).first
            scroll_ms = budget.slice_ms(0.15, 600)
            if scroll_ms:
                locator.scroll_into_view_if_needed(timeout=scroll_ms)
            hover_ms = budget.slice_ms(0.25)
            if hover_ms:
                locator.hover(timeout=hover_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            force_ms = budget.slice_ms(0.2)
            if force_ms:
                page.hover(selector, force=True, timeout=force_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            hovered = page.evaluate(
                """(sel) => {
                    const el = document.querySelector(sel);
                    if (el) {
                        el.scrollIntoView();
                        ['mouseover', 'mousemove', 'mouseenter'].forEach((type) => {
                            el.dispatchEvent(new MouseEvent(type, {bubbles: true}));
                        });
                        return true;
                    }
                    return false;
                }""",
                selector,
            )
            if hovered is True:
                return
        except Exception:
            pass

    raise RuntimeError(_action_failure_message("悬停", selector, budget, desc))


def _robust_scroll(page, selector: str, direction: str, amount: int, desc: str = "", *, timeout_ms: int | None = None) -> None:
    """健壮滚动：在元素内或页面上滚动指定方向和距离."""
    amount = int(amount) if amount else 500
    delta = -amount if direction == "up" else amount
    budget = _StepBudget(timeout_ms)

    # 第一次尝试：使用 page.mouse.wheel 在页面级滚动（先定位元素中心）
    try:
        if selector:
            locator = page.locator(selector).first
            box_ms = budget.slice_ms(0.35, 1000)
            try:
                box = locator.bounding_box(timeout=box_ms) if box_ms else None
            except Exception:
                box = None
            if box:
                page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.wheel(0, delta)
        return
    except Exception:
        pass

    # 第二次尝试：JS scrollTop/scrollLeft
    try:
        page.evaluate(
            """(args) => {
                const [sel, dir, amt] = args;
                const el = sel ? document.querySelector(sel) : document.documentElement;
                if (!el) return false;
                if (dir === 'up') {
                    el.scrollTop -= amt;
                } else {
                    el.scrollTop += amt;
                }
                return true;
            }""",
            [selector, direction, amount],
        )
        return
    except Exception:
        pass

    # 兜底：window.scrollBy
    try:
        page.evaluate(
            """(args) => {
                const [dir, amt] = args;
                window.scrollBy(0, dir === 'up' ? -amt : amt);
                return true;
            }""",
            [direction, amount],
        )
    except Exception:
        pass


def _robust_drag(page, source: str, target: str, desc: str = "", *, timeout_ms: int | None = None) -> None:
    """健壮拖拽：使用 drag_to → 手动 mouse down/move/up 兜底 → JS drag 事件."""
    budget = _StepBudget(timeout_ms)

    # 第一次尝试：使用 drag_to
    if not budget.expired():
        try:
            source_loc = page.locator(source).first
            target_loc = page.locator(target).first
            drag_ms = budget.slice_ms(0.45)
            if drag_ms:
                source_loc.drag_to(target_loc, timeout=drag_ms)
            return
        except Exception:
            pass

    # 第二次尝试：手动 mouse.down → mouse.move → mouse.up
    if not budget.expired():
        try:
            source_loc = page.locator(source).first
            target_loc = page.locator(target).first
            box_ms = budget.slice_ms(0.2, 600)
            source_box = source_loc.bounding_box(timeout=box_ms) if box_ms else None
            target_ms = budget.slice_ms(0.15, 500)
            target_box = target_loc.bounding_box(timeout=target_ms) if target_ms else None
            if source_box and target_box:
                page.mouse.move(source_box["x"] + source_box["width"] / 2,
                                source_box["y"] + source_box["height"] / 2)
                page.mouse.down()
                steps = 5
                for i in range(1, steps + 1):
                    page.mouse.move(
                        source_box["x"] + (target_box["x"] - source_box["x"]) * i / steps
                        + target_box["width"] / 2 * (i / steps),
                        source_box["y"] + (target_box["y"] - source_box["y"]) * i / steps
                        + target_box["height"] / 2 * (i / steps),
                        steps=2,
                    )
                page.mouse.move(target_box["x"] + target_box["width"] / 2,
                                target_box["y"] + target_box["height"] / 2)
                page.mouse.up()
                return
        except Exception:
            pass

    # 第三次尝试：HTML5 drag and drop via JS（dispatch dragstart/drop 事件）
    if not budget.expired():
        try:
            dragged = page.evaluate(
                """(args) => {
                    const [srcSel, tgtSel] = args;
                    const src = document.querySelector(srcSel);
                    const tgt = document.querySelector(tgtSel);
                    if (!src || !tgt) return false;
                    const dataTransfer = new DataTransfer();
                    src.dispatchEvent(new DragEvent('dragstart', {bubbles: true, dataTransfer}));
                    tgt.dispatchEvent(new DragEvent('drop', {bubbles: true, dataTransfer}));
                    src.dispatchEvent(new DragEvent('dragend', {bubbles: true, dataTransfer}));
                    return true;
                }""",
                [source, target],
            )
            if dragged is True:
                return
        except Exception:
            pass

    raise RuntimeError(f"拖拽失败: 未找到或无法拖拽源元素 {source} 到目标元素 {target}")


def _robust_upload(page, selector: str, file_path: str, desc: str = "", *, timeout_ms: int | None = None) -> None:
    """健壮文件上传：使用 set_input_files → 滚动定位 → 显示隐藏控件后设置（共享单步预算）."""
    import os

    if not file_path:
        raise ValueError("upload 操作需要 file_path")

    if not os.path.isabs(file_path):
        file_path = os.path.abspath(file_path)
    if not os.path.exists(file_path):
        raise FileNotFoundError(f"上传文件不存在: {file_path}")

    budget = _StepBudget(timeout_ms)

    first_ms = budget.slice_ms(0.4)
    if first_ms:
        try:
            page.set_input_files(selector, file_path, timeout=first_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            locator = page.locator(selector).first
            scroll_ms = budget.slice_ms(0.15, 600)
            if scroll_ms:
                locator.scroll_into_view_if_needed(timeout=scroll_ms)
            upload_ms = budget.slice_ms(0.25)
            if upload_ms:
                locator.set_input_files(file_path, timeout=upload_ms)
            return
        except Exception:
            pass

    if not budget.expired():
        try:
            page.evaluate(
                """() => {
                    document.querySelectorAll('input[type=file]').forEach((el) => {
                        el.style.display = 'block';
                        el.style.visibility = 'visible';
                        el.style.opacity = '1';
                    });
                    return true;
                }"""
            )
            upload_ms = budget.slice_ms(0.2)
            if upload_ms:
                page.set_input_files(selector, file_path, timeout=upload_ms)
            return
        except Exception:
            pass

    raise RuntimeError(_action_failure_message("上传", selector, budget, desc))


def _format_url_policy_error(reason: str) -> str:
    return (
        f"URL 策略拒绝: {reason}。"
        "如需访问内网/本机测试地址，请在「环境管理」开启对应环境的"
        "「允许访问内网地址」并将其绑定到此 UI 用例。"
    )


def resolve_ui_case_environment(
    db: Session,
    case,
    current_user=None,
) -> tuple[bool, str]:
    """Resolve (allow_private, resolved_start_url) for a UI test case."""
    environment_id = getattr(case, "environment_id", None)
    start_url = str(getattr(case, "url", "") or "")
    if not environment_id:
        return False, start_url

    from app.models.environment import Environment
    from app.services.project_access import ensure_resource_role
    from app.services.url_resolver import resolve_request_url

    env = db.get(Environment, environment_id)
    if not env:
        return False, start_url
    if current_user is not None:
        ensure_resource_role(
            db, current_user, env, "viewer", owner_field="created_by"
        )
    allow_private = bool(getattr(env, "allow_private", False))
    variables = dict(getattr(env, "variables", None) or {})
    resolved_url = resolve_request_url(start_url, env.base_url, variables)
    return allow_private, resolved_url


def _robust_download(
    page,
    selector: str,
    save_path: str,
    desc: str = "",
    *,
    url_policy=None,
    timeout_ms: int | None = None,
) -> str:
    """健壮下载：监听 download 事件 → 点击触发 → 保存到指定路径.

    返回实际保存路径。
    """
    import os

    if not save_path:
        raise ValueError("download 操作需要 save_path")

    save_dir = os.path.dirname(os.path.abspath(save_path))
    os.makedirs(save_dir, exist_ok=True)
    budget = _StepBudget(timeout_ms)

    # 第一次尝试：使用 expect_download
    if not budget.expired():
        try:
            download_wait_ms = budget.slice_ms(0.5, 4000)
            click_ms = budget.slice_ms(0.2)
            with page.expect_download(timeout=download_wait_ms) as download_info:
                try:
                    if click_ms:
                        page.click(selector, timeout=click_ms)
                except Exception:
                    force_ms = budget.slice_ms(0.15)
                    if force_ms:
                        page.click(selector, force=True, timeout=force_ms)
            download = download_info.value
            download.save_as(save_path)
            return save_path
        except Exception:
            pass

    # 第二次尝试：注册 download 事件回调后点击
    if not budget.expired():
        try:
            downloaded_path = {"path": None}

            def _on_download(download):
                try:
                    download.save_as(save_path)
                    downloaded_path["path"] = save_path
                except Exception:
                    pass

            page.on("download", _on_download)
            click_ms = budget.slice_ms(0.3)
            try:
                if click_ms:
                    page.click(selector, timeout=click_ms)
            except Exception:
                force_ms = budget.slice_ms(0.15)
                if force_ms:
                    page.click(selector, force=True, timeout=force_ms)
            # 等待下载完成
            page.wait_for_timeout(min(500, budget.remaining_ms()))
            if downloaded_path["path"]:
                return downloaded_path["path"]
            page.remove_listener("download", _on_download)
        except Exception:
            pass

    # 兜底：直接获取链接 href 并用 JS fetch 下载（仅适用于直接链接）
    try:
        href_ms = budget.slice_ms(0.2, 800)
        href = page.get_attribute(selector, "href", timeout=href_ms) if href_ms else None
        if href:
            base = page.url
            from urllib.parse import urljoin
            full_url = urljoin(base, href)
            data, _ = fetch_url_bytes(full_url, timeout=30.0, url_policy=url_policy)
            Path(save_path).write_bytes(data)
            return save_path
    except Exception:
        pass

    raise RuntimeError(_action_failure_message("下载", selector, budget, desc))


# ---------------------------------------------------------------------------
# Playwright UI 测试执行引擎
# ---------------------------------------------------------------------------

def _expand_step_groups(
    steps: list[dict],
    db: Session | None,
    _visited: frozenset[str] | None = None,
    _depth: int = 0,
) -> list[dict]:
    """递归展开步骤组引用，返回扁平化的步骤列表.

    遇到 action="step_group" 时：
    1. 从数据库查询 step_library_id 对应的步骤组
    2. 递归展开其子步骤（支持嵌套，含循环引用与最大深度检测）
    3. 递增 step_library 的 usage_count
    """
    if not db:
        return list(steps)
    if _depth > 10:
        raise ValueError("步骤组嵌套深度超过上限 (10)")
    from app.models.step_library import StepLibrary

    visited = _visited or frozenset()
    flat: list[dict] = []
    for step in steps:
        if step.get("action") == "step_group":
            sg_id = step.get("step_library_id")
            if not sg_id:
                # 缺少 step_library_id，跳过该步骤
                continue
            if sg_id in visited:
                raise ValueError(f"检测到步骤组循环引用: {sg_id}")
            sg = db.get(StepLibrary, sg_id)
            if not sg:
                raise ValueError(f"步骤组不存在: {sg_id}")
            # 递增引用计数
            try:
                sg.usage_count = (sg.usage_count or 0) + 1
                db.commit()
            except Exception:
                db.rollback()
            # 递归展开子步骤
            sub_steps = _expand_step_groups(
                sg.steps or [], db, _visited=visited | {sg_id}, _depth=_depth + 1
            )
            flat.extend(sub_steps)
        else:
            flat.append(dict(step))
    return flat


def _execute_steps_with_playwright(
    url: str,
    browser_type: str,
    steps: list[dict],
    db: Session | None = None,
    *,
    job_id: str | None = None,
    artifact_dir: str | None = None,
    allow_private: bool | None = None,
) -> dict:
    """使用 Playwright 执行 UI 测试步骤，返回执行结果.

    支持的步骤动作：
    - navigate: 导航到指定 URL（value 为 URL，或默认用例起始 URL）
    - click: 点击元素（selector 为 CSS/XPath 选择器）
    - input: 在输入框中输入文本（selector + value）
    - assert: 断言元素文本包含指定值（selector + value）
    - wait: 等待指定秒数（value 为数字字符串）
    - screenshot: 截图
    - select: 选择下拉选项（selector + value）
    - press: 按键（selector + value 为键名如 Enter/Tab）
    - hover: 悬停元素（selector）
    - drag: 拖拽元素（source + target）
    - scroll: 滚动页面或元素（selector 可选 + direction[up/down] + amount）
    - upload: 上传文件（selector + file_path/artifact_id，file_path 不存在时回退用 value）
    - download: 下载文件（selector + save_path/artifact_id，save_path 不存在时回退用 value）
    - step_group: 引用可复用步骤组，执行前会被展开为子步骤

    Phase 4 UI 增强：
    - 启用 Playwright Trace，执行结束保存到 ``{artifact_dir}/trace_{job_id}.zip``
    - 聚合 console.error / pageerror，返回在 ``errors`` 字段
    - 步骤失败时捕获当前 DOM 快照，附加到 ``step_info["dom_snapshot"]``
    """
    from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

    # 展开所有 step_group 引用，得到扁平化步骤列表
    flat_steps = _expand_step_groups(steps, db)
    url_policy = build_url_policy(allow_private)

    step_results: list[dict] = []
    passed = 0
    failed = 0
    error_msg = None
    screenshots: list[str] = []  # base64 截图列表
    failure_screenshots: list[str] = []  # 失败现场截图（优先持久化）
    # Phase 4: console.error / pageerror / 网络错误聚合
    errors: list[dict] = []
    trace_path: str | None = None

    browser_map = {
        "chrome": "chromium",
        "firefox": "firefox",
        "edge": "chromium",  # Edge 基于 Chromium
    }
    pw_browser = browser_map.get(browser_type, "chromium")
    # edge 使用 channel 参数
    channel = "msedge" if browser_type == "edge" else None

    try:
        with sync_playwright() as p:
            browser_launcher = getattr(p, pw_browser, p.chromium)
            launch_kwargs = {"headless": True}
            if channel:
                launch_kwargs["channel"] = channel
            try:
                browser = browser_launcher.launch(**launch_kwargs)
            except Exception:
                # 如果指定 channel 失败（如 Edge 未安装），回退到普通 Chromium
                browser = browser_launcher.launch(headless=True)

            # Phase 4: 通过 context 创建 page，以便启用 tracing
            context = browser.new_context(
                viewport={"width": 1280, "height": 720},
                locale="zh-CN",
            )
            # 启用 Trace 收集
            try:
                context.tracing.start(
                    screenshots=True, snapshots=True, sources=True
                )
            except Exception:
                # 极少数情况下 tracing 不可用，不应阻断主流程
                pass

            page = context.new_page()
            # 设置默认超时
            page.set_default_timeout(_resolve_step_timeout_ms())

            # Phase 4: 注册 console / pageerror 事件聚合
            def _on_console(msg):
                try:
                    if msg.type == "error":
                        errors.append({"type": "console", "text": msg.text})
                except Exception:
                    pass

            def _on_pageerror(err):
                try:
                    errors.append({"type": "pageerror", "text": str(err)})
                except Exception:
                    pass

            def _on_request_failed(request):
                try:
                    errors.append({
                        "type": "network",
                        "text": f"{request.method} {request.url} failed",
                        "url": request.url,
                    })
                except Exception:
                    pass

            try:
                page.on("console", _on_console)
                page.on("pageerror", _on_pageerror)
                page.on("requestfailed", _on_request_failed)
            except Exception:
                pass

            # 第一步：若首步不是 navigate，先加载用例起始 URL（避免在 about:blank 上执行）
            current_url = url
            first_action = str(flat_steps[0].get("action") or "").strip() if flat_steps else ""
            if url and first_action != "navigate":
                ok, reason = url_policy.validate(url)
                if not ok:
                    raise ValueError(_format_url_policy_error(reason))
                page.goto(url, wait_until="domcontentloaded")
                current_url = url
            for idx, step in enumerate(flat_steps):
                action = step.get("action", "")
                selector = step.get("selector")
                value = step.get("value")
                desc = step.get("description", "")
                # 扩展字段：用于 hover/drag/scroll/upload/download 等新动作
                source_sel = step.get("source")
                target_sel = step.get("target")
                direction = step.get("direction", "down")
                amount = step.get("amount", 500)
                artifact_id = step.get("artifact_id")
                file_path = step.get("file_path") or step.get("value")
                save_path = step.get("save_path") or step.get("value")
                step_timeout_ms = _resolve_step_timeout_ms(step)
                step_start = time.time()
                step_info = {
                    "step": idx + 1,
                    "action": action,
                    "selector": selector,
                    "value": value,
                    "description": desc,
                    "status": "passed",
                    "duration": 0,
                    "error": None,
                }

                try:
                    if action == "navigate":
                        target_url = value or url
                        ok, reason = url_policy.validate(target_url)
                        if not ok:
                            raise ValueError(_format_url_policy_error(reason))
                        page.goto(target_url, wait_until="domcontentloaded")
                        current_url = target_url
                        step_info["message"] = f"导航到 {target_url}"

                    elif action == "click":
                        if not selector:
                            raise ValueError("click 操作需要 selector")
                        _robust_click(page, selector, desc, timeout_ms=step_timeout_ms)
                        step_info["message"] = f"点击 {selector}"

                    elif action == "input":
                        if not selector:
                            raise ValueError("input 操作需要 selector")
                        _robust_input(page, selector, value or "", desc, timeout_ms=step_timeout_ms)
                        step_info["message"] = f"输入 '{value}' 到 {selector}"

                    elif action == "assert":
                        if not selector:
                            raise ValueError("assert 操作需要 selector")
                        expected_value = "" if value is None else str(value)
                        if not expected_value.strip():
                            raise ValueError("assert 操作需要非空的期望值 (value)")
                        # 等待元素出现
                        page.wait_for_selector(selector, timeout=step_timeout_ms)
                        actual_text = page.inner_text(selector)
                        if expected_value not in actual_text:
                            raise AssertionError(
                                f"断言失败: 期望包含 '{expected_value}'，实际为 '{actual_text}'"
                            )
                        step_info["message"] = f"断言 {selector} 包含 '{expected_value}'"

                    elif action == "wait":
                        raw_wait = float(value) if value else 1.0
                        wait_sec = max(0.0, min(raw_wait, 30.0))
                        time.sleep(wait_sec)
                        step_info["message"] = f"等待 {wait_sec}s"

                    elif action == "screenshot":
                        screenshot_bytes = page.screenshot()
                        import base64
                        screenshot_b64 = base64.b64encode(screenshot_bytes).decode("utf-8")
                        screenshots.append(screenshot_b64)
                        step_info["message"] = "截图成功"
                        step_info["screenshot"] = True

                    elif action == "select":
                        if not selector:
                            raise ValueError("select 操作需要 selector")
                        _robust_select(page, selector, value or "", desc, timeout_ms=step_timeout_ms)
                        step_info["message"] = f"选择 {selector} = '{value}'"

                    elif action == "press":
                        if not selector:
                            raise ValueError("press 操作需要 selector")
                        _robust_press(page, selector, value or "Enter", desc, timeout_ms=step_timeout_ms)
                        step_info["message"] = f"按键 {value} on {selector}"

                    elif action == "hover":
                        if not selector:
                            raise ValueError("hover 操作需要 selector")
                        _robust_hover(page, selector, desc, timeout_ms=step_timeout_ms)
                        step_info["message"] = f"悬停 {selector}"

                    elif action == "drag":
                        if not source_sel or not target_sel:
                            raise ValueError("drag 操作需要 source 和 target")
                        _robust_drag(page, source_sel, target_sel, desc, timeout_ms=step_timeout_ms)
                        step_info["message"] = f"拖拽 {source_sel} → {target_sel}"

                    elif action == "scroll":
                        # selector 可选，不传则滚动整个页面
                        _robust_scroll(page, selector or "", direction, amount, desc, timeout_ms=step_timeout_ms)
                        step_info["message"] = f"滚动 {direction} {amount}px"

                    elif action == "upload":
                        if not selector:
                            raise ValueError("upload 操作需要 selector")
                        # SEC-06: 优先 artifact_id，回退 file_path（需校验）
                        resolved_path = resolve_artifact_path(artifact_id, file_path)
                        _robust_upload(page, selector, resolved_path, desc, timeout_ms=step_timeout_ms)
                        step_info["message"] = f"上传文件 {resolved_path}"

                    elif action == "download":
                        if not selector:
                            raise ValueError("download 操作需要 selector")
                        # SEC-06: 校验保存路径安全性（artifact_id 为未来保存到对象存储预留）
                        resolved_path = resolve_artifact_path(
                            artifact_id,
                            save_path,
                            for_write=True,
                        )
                        actual_path = _robust_download(
                            page,
                            selector,
                            resolved_path,
                            desc,
                            url_policy=url_policy,
                            timeout_ms=step_timeout_ms,
                        )
                        step_info["message"] = f"下载文件到 {actual_path}"
                        step_info["save_path"] = actual_path

                    else:
                        raise ValueError(f"不支持的动作类型: {action}")

                    step_info["duration"] = round(time.time() - step_start, 3)
                    passed += 1

                except Exception as e:
                    step_info["status"] = "failed"
                    step_info["duration"] = round(time.time() - step_start, 3)
                    step_info["error"] = str(e)
                    failed += 1
                    # 截图记录失败现场
                    try:
                        screenshot_bytes = page.screenshot()
                        import base64
                        screenshot_b64 = base64.b64encode(screenshot_bytes).decode("utf-8")
                        screenshots.append(screenshot_b64)
                        failure_screenshots.append(screenshot_b64)
                        step_info["screenshot"] = True
                        step_info["screenshot_error"] = True
                    except Exception:
                        pass
                    # Phase 4: 失败步骤 DOM 快照（入库前截断并脱敏，避免 SQLite 膨胀）
                    try:
                        dom_snapshot = truncate_dom_snapshot(page.content())
                        step_info["dom_snapshot"] = dom_snapshot
                    except Exception:
                        pass
                    # 失败后停止后续步骤
                    error_msg = f"步骤 {idx + 1} ({action}) 失败: {e}"
                    step_results.append(step_info)
                    break

                step_results.append(step_info)

            # 最终截图
            try:
                final_screenshot = page.screenshot()
                import base64
                final_b64 = base64.b64encode(final_screenshot).decode("utf-8")
                screenshots.append(final_b64)
            except Exception:
                pass

            # Phase 4: 停止 Trace 并保存到 artifact_dir
            try:
                if artifact_dir and job_id:
                    import os
                    os.makedirs(artifact_dir, exist_ok=True)
                    trace_path = os.path.join(artifact_dir, f"trace_{job_id}.zip")
                    context.tracing.stop(path=trace_path)
                else:
                    # 未指定保存路径时仅停止收集，不落盘
                    context.tracing.stop()
            except Exception:
                pass

            browser.close()

    except Exception as e:
        error_msg = f"浏览器启动/执行异常: {e}"
        if not step_results:
            step_results.append({
                "step": 0,
                "action": "init",
                "status": "error",
                "duration": 0,
                "error": str(e),
            })
        failed += 1

    total = len(flat_steps)
    status = "passed" if failed == 0 and passed > 0 else ("failed" if failed > 0 else "error")

    # P2-06: 入库步骤结果做 DOM 截断；截图优先保留失败现场，并限制数量/总大小
    persisted_steps = sanitize_step_results(step_results)
    failed_shots = collect_persistable_screenshots(failure_screenshots)
    all_shots = collect_persistable_screenshots(screenshots)
    persisted_shots = failed_shots if failed_shots else all_shots
    if failed_shots and len(persisted_shots) < MAX_PERSISTED_SCREENSHOTS:
        for shot in all_shots:
            if len(persisted_shots) >= MAX_PERSISTED_SCREENSHOTS:
                break
            if shot not in persisted_shots:
                persisted_shots.append(shot)

    return {
        "status": status,
        "total_steps": total,
        "passed_steps": passed,
        "failed_steps": failed,
        "error": error_msg,
        "steps": persisted_steps,
        "screenshots": screenshots,
        "persisted_screenshots": persisted_shots,
        "final_url": current_url if "current_url" in locals() else url,
        # Phase 4 新增字段
        "errors": errors,
        "trace_path": trace_path,
    }


def _execute_with_retry(
    url: str,
    browser_type: str,
    steps: list[dict],
    retry_count: int = 0,
    retry_interval: float = 2.0,
    db: Session | None = None,
    *,
    job_id: str | None = None,
    artifact_dir: str | None = None,
    allow_private: bool | None = None,
) -> tuple[dict, list[dict], int]:
    """执行 UI 测试步骤，失败时按 retry_count 自动重试.

    在 _execute_steps_with_playwright 外层包裹重试逻辑：
    - 首次执行 + 最多 retry_count 次重试
    - 任意一次成功即停止，最终状态取首次成功的结果
    - 每次尝试之间等待 retry_interval 秒

    Phase 4: 透传 job_id / artifact_dir 以启用 Playwright Trace 保存。

    返回: (最终结果, 每次尝试摘要列表, 最终成功尝试序号)
    """
    total_attempts = max(retry_count + 1, 1)
    retry_attempts: list[dict] = []
    final_result: dict | None = None
    final_attempt_num = total_attempts

    for attempt in range(total_attempts):
        attempt_start = time.time()
        result = _execute_steps_with_playwright(
            url=url,
            browser_type=browser_type,
            steps=steps,
            db=db,
            job_id=job_id,
            artifact_dir=artifact_dir,
            allow_private=allow_private,
        )
        attempt_duration = round(time.time() - attempt_start, 3)
        retry_attempts.append({
            "attempt": attempt + 1,
            "status": result["status"],
            "duration": attempt_duration,
            "error": result["error"],
        })
        final_result = result
        final_attempt_num = attempt + 1
        # 通过则不再重试
        if result["status"] == "passed":
            break
        # 未通过且还有重试机会，则等待后重试
        if attempt < total_attempts - 1 and retry_interval > 0:
            time.sleep(retry_interval)

    return final_result, retry_attempts, final_attempt_num


def execute_ui_case(
    *,
    url: str,
    browser_type: str,
    steps: list[dict],
    retry_count: int = 0,
    retry_interval: float = 2.0,
    db: Session | None = None,
    job_id: str | None = None,
    artifact_dir: str | None = None,
    allow_private: bool | None = None,
) -> tuple[dict, list[dict], int]:
    """执行 UI 测试用例的公共入口.

    Phase 4: 可选传入 job_id / artifact_dir 以启用 Playwright Trace 保存。

    返回: (最终结果, 每次尝试摘要列表, 最终成功尝试序号)
    """
    return _execute_with_retry(
        url=url,
        browser_type=browser_type,
        steps=steps,
        retry_count=retry_count,
        retry_interval=retry_interval,
        db=db,
        job_id=job_id,
        artifact_dir=artifact_dir,
        allow_private=allow_private,
    )
