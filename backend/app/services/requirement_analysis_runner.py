"""需求分析的异步执行.

为什么需要：
    分析一次需求会真实调用多模态模型读页面原型图，实测两张图约 93 秒，
    原型图更多时更久。同步 HTTP 请求不但会撞上前端超时，还要求用户一直
    守着页面。改成后台执行后，用户点一下就能离开，回来再看结果。

为什么不复用 JobService：
    现有任务中心按 job_type 分发到 api_case / ui_case / ui_suite /
    performance / ai_ui_optimize 五种执行器，并联动缺陷、通知、artifact
    等模块。需求分析不产出这些，硬接进去要改 6 处分发逻辑，风险和收益不
    匹配。这里用一个专用的轻量执行器，只做三件事：跑分析、写进度、落结果。

状态流转：
    queued → running → succeeded / failed
    历史分析记录在迁移里被标为 succeeded，不受影响。
"""
from __future__ import annotations

import logging
import threading
from contextlib import suppress
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.requirement import Requirement
from app.models.requirement_document import (
    RequirementAnalysis,
    RequirementDocument,
)
from app.services.knowledge_base_service import KnowledgeBaseService
from app.services.requirement_analysis_service import (
    analyze_requirement,
    render_markdown,
)
from app.services.requirement_document_parser import (
    extract_image_data_urls,
    strip_image_markers,
)

logger = logging.getLogger(__name__)

# 同一需求同时只允许一个分析任务在跑，避免重复消耗模型配额
_running_lock = threading.Lock()
_running: set[str] = set()

_knowledge_service = KnowledgeBaseService()


def is_running(analysis_id: str) -> bool:
    with _running_lock:
        return analysis_id in _running


def running_count() -> int:
    """当前仍在执行的分析数量.

    供测试收尾使用：后台线程若在测试结束后继续写库，会污染下一个测试
    （内存数据库被重建，UPDATE 匹配不到行 → StaleDataError）。按线程名
    判断不可靠（线程可能在收尾阶段已改名），这里以登记表为准。
    """
    with _running_lock:
        return len(_running)


def reset_running_registry() -> None:
    """清空「运行中」登记（仅供测试或在确认无存活线程时使用）.

    为什么需要：``_running`` 是模块级全局状态，跨测试文件共享。若某个测试
    因异常导致线程未正常收尾，登记会永久残留，后续测试的收尾等待就会一直
    超时。测试隔离场景下清空是安全的——进程内不会真的有跨测试存活的线程
    需要等待。
    """
    with _running_lock:
        _running.clear()
    _pending_options.clear()


def _mark(
    db,
    analysis: RequirementAnalysis,
    *,
    status: str | None = None,
    progress: str | None = None,
    error: str | None = None,
) -> None:
    """更新状态并提交；进度写库才能被前端轮询到."""
    if status is not None:
        analysis.status = status
    if progress is not None:
        analysis.progress = progress
    if error is not None:
        analysis.error_message = error
    db.commit()


def collect_requirement_payload(
    db, requirement: Requirement
) -> tuple[str, list[str]]:
    """汇总需求正文与页面原型图.

    返回 ``(正文, 原型图 data URL 列表)``。图片标记会从正文里剔除，
    避免超长 base64 撑爆提示词——图片走多模态通道单独发送。
    """
    blocks: list[str] = []
    if requirement.description:
        blocks.append(requirement.description)
    if requirement.acceptance_criteria:
        blocks.append(f"验收标准：\n{requirement.acceptance_criteria}")

    documents = (
        db.execute(
            select(RequirementDocument).where(
                RequirementDocument.requirement_id == requirement.id
            )
        )
        .scalars()
        .all()
    )
    images: list[str] = []
    for document in documents:
        raw = (document.content or "").strip()
        images.extend(extract_image_data_urls(raw))
        text = strip_image_markers(raw)
        if text:
            blocks.append(f"【附件：{document.filename}】\n{text}")
    return "\n\n".join(blocks).strip(), images


# 一次性参数（补充要求、是否用附件）通过内存传给后台任务，不落库。
# 分析是短周期任务，进程重启后此类任务会保持 queued，前端可重新发起。
_pending_options: dict[str, dict[str, Any]] = {}


def set_pending_options(analysis_id: str, options: dict[str, Any]) -> None:
    _pending_options[analysis_id] = options


def _take_pending_options(analysis_id: str) -> dict[str, Any]:
    return _pending_options.pop(analysis_id, {})


def session_factory_for(db) -> Any:
    """基于调用方当前会话的引擎，构造后台线程用的会话工厂.

    为什么需要：后台线程不能用请求作用域的 Session（请求结束就关闭），
    但也不能无脑用全局 SessionLocal——测试注入的是内存库，全局 SessionLocal
    指向另一个库，后台线程会「找不到」刚创建的分析记录。

    复用当前会话的 bind，既能拿到正确数据库，又为后台线程新建独立会话。
    """
    bind = db.get_bind()
    return lambda: Session(bind=bind)


def run_analysis(analysis_id: str, session_factory: Any | None = None) -> None:
    """在后台线程中执行一次分析，把结果写回同一条分析记录.

    失败不会抛出到调用方（已经是后台），而是落到 ``status=failed`` +
    ``error_message``，前端轮询时能看到具体原因并重试。

    ``session_factory`` 允许注入会话工厂：生产走默认的 SessionLocal，
    测试可注入自己的内存库会话，否则后台线程连的是另一个数据库、
    根本看不到刚创建的分析记录。
    """
    options = _take_pending_options(analysis_id)
    db = (session_factory or SessionLocal)()
    try:
        analysis = db.get(RequirementAnalysis, analysis_id)
        if analysis is None:
            logger.warning("分析任务 %s 不存在，跳过", analysis_id)
            return

        _mark(db, analysis, status="running", progress="正在汇总需求内容…")

        requirement = db.get(Requirement, analysis.requirement_id)
        if requirement is None:
            _mark(db, analysis, status="failed", error="需求已删除")
            return

        text, images = collect_requirement_payload(db, requirement)
        # 关闭「使用附件」时不把图片交给模型
        if options.get("use_documents") is False:
            images = []
        # 追加的补充要求参与分析，实现「补充、调整或重新梳理」
        question = (options.get("question") or "").strip()
        if question:
            text = f"{text}\n\n测试人员补充要求：{question}"

        if not text.strip() and not images:
            _mark(
                db,
                analysis,
                status="failed",
                error="需求没有可分析的内容，请补充描述或上传文档",
            )
            return

        progress = (
            f"正在调用大模型分析（含 {len(images)} 张页面原型图），请稍候…"
            if images
            else "正在调用大模型分析…"
        )
        _mark(db, analysis, progress=progress)

        knowledge_context = ""
        if analysis.knowledge_base_id:
            try:
                knowledge_context, _ = _knowledge_service.retrieve_for_prompt(
                    db,
                    analysis.knowledge_base_id,
                    f"{requirement.title}\n{text[:2000]}",
                )
            except Exception as exc:  # noqa: BLE001 - 知识库失败不该中断分析
                logger.warning("检索知识库失败，忽略上下文：%s", exc)

        fallback_reason: list[str] = []
        result = analyze_requirement(
            title=requirement.title,
            text=text,
            knowledge_context=knowledge_context,
            prototype_images=images,
            fallback_reason=fallback_reason,
        )

        analysis.engine = result.engine
        analysis.function_items = result.function_items
        analysis.ui_descriptions = result.ui_descriptions
        analysis.clarifications = result.clarifications
        analysis.markdown = render_markdown(
            result.function_items,
            result.ui_descriptions,
            result.clarifications,
        )
        analysis.status = "succeeded"
        analysis.progress = (
            f"已完成（{len(images)} 张原型图参与分析）" if images else "已完成"
        )
        analysis.error_message = None
        if fallback_reason:
            analysis.progress = f"已完成，但回退到规则引擎：{fallback_reason[-1]}"
        db.commit()
        logger.info("需求分析 %s 完成，引擎=%s", analysis_id, result.engine)
    except BaseException as exc:  # noqa: BLE001 - 后台任务必须兜住所有异常含取消/退出
        logger.exception("需求分析 %s 执行失败", analysis_id)
        with suppress(Exception):
            db.rollback()
        try:
            analysis = db.get(RequirementAnalysis, analysis_id)
            if analysis is not None:
                _mark(
                    db,
                    analysis,
                    status="failed",
                    error=f"{type(exc).__name__}: {exc}",
                )
        except Exception:  # noqa: BLE001
            logger.exception("写入失败状态时出错")
        if not isinstance(exc, Exception):
            raise
    finally:
        # 先关闭会话再移除登记：登记表是「是否仍在写库」的对外信号，
        # 若先移除登记，等待方会以为已结束，实际还有一次 commit/close 在飞，
        # 可能与下一个测试重建的数据库互相干扰。
        try:
            db.close()
        finally:
            with _running_lock:
                _running.discard(analysis_id)


def start_analysis(
    analysis_id: str, session_factory: Any | None = None
) -> bool:
    """启动后台线程执行分析；已在运行时返回 False."""
    with _running_lock:
        if analysis_id in _running:
            return False
        _running.add(analysis_id)

    thread = threading.Thread(
        target=run_analysis,
        args=(analysis_id, session_factory),
        name=f"requirement-analysis-{analysis_id[:8]}",
        daemon=True,
    )
    try:
        thread.start()
    except Exception:
        with _running_lock:
            _running.discard(analysis_id)
        raise
    return True
