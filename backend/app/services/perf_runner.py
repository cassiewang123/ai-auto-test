"""压测执行服务（功能14/15/16/17 核心逻辑）.

将原 run 端点的执行逻辑重构为可在后台线程运行的服务函数，支持：
- 多种压测模式（steady/ramp/peak/custom）按 stages 分阶段调度并发
- 服务器监控采集（ServerMonitor，每秒一帧）
- 实时指标快照写入内存存储（供 /realtime 轮询）
- 压测结束自动评估 SLA 阈值
- 持久化 PerformanceResult 与 PerfMetric 记录
"""
from __future__ import annotations

import logging
import threading
import time
import uuid as _uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models.perf_metric import PerfMetric
from app.models.performance_result import PerformanceResult
from app.models.performance_test import PerformanceTest
from app.models.test_case import TestCase
from app.services import perf_realtime
from app.services.locust_runner import LocustRunner, StressTestConfig
from app.services.server_monitor import ServerMonitor

logger = logging.getLogger(__name__)

MAX_CONCURRENT_USERS = 100
ERROR_BACKOFF_INITIAL_SECONDS = 0.05
ERROR_BACKOFF_MAX_SECONDS = 1.0


def _percentile(sorted_values: list[float], pct: float) -> float:
    """计算分位数（pct 为 0-100）."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    k = (len(sorted_values) - 1) * (pct / 100.0)
    f = int(k)
    c = min(f + 1, len(sorted_values) - 1)
    if f == c:
        return sorted_values[f]
    return sorted_values[f] + (sorted_values[c] - sorted_values[f]) * (k - f)


def _seconds_to_milliseconds(value: float) -> float:
    """Convert execution-engine durations to the performance metric unit."""
    return max(0.0, float(value)) * 1000.0


def _build_request_def_from_case(
    case: TestCase,
    *,
    base_url: str | None = None,
    cookies: list[dict[str, Any]] | None = None,
    variables: dict[str, Any] | None = None,
):
    """从 TestCase 模型构建 RequestDefinition（避免在子线程访问 ORM session）."""
    from app.schemas.execution import RequestDefinition  # noqa: E402
    from app.services.url_resolver import resolve_request_url

    headers = dict(case.headers or {})
    if cookies:
        pairs = [
            f"{c.get('name')}={c.get('value', '')}"
            for c in cookies
            if c.get("name")
        ]
        if pairs:
            existing = headers.get("Cookie") or headers.get("cookie") or ""
            joined = "; ".join(pairs)
            headers["Cookie"] = f"{existing}; {joined}" if existing else joined
            headers.pop("cookie", None)

    resolved_url = resolve_request_url(case.url, base_url, variables)

    return RequestDefinition(
        method=case.method,
        url=resolved_url,
        headers=headers,
        params=dict(case.params or {}),
        body=case.body,
        graphql_query=case.graphql_query,
        files=list(case.files) if case.files else None,
        extract_rules=list(case.extract_rules or []),
        timeout=30.0,
    )


def _build_stress_config(test_config: dict[str, Any]) -> StressTestConfig:
    """从前端 config JSON 构建 StressTestConfig."""
    mode = str(test_config.get("mode", "steady") or "steady")
    users = int(test_config.get("users", 1) or 1)
    spawn_rate = float(test_config.get("spawn_rate", 1) or 1)
    duration = int(test_config.get("duration", 10) or 10)

    kwargs: dict[str, Any] = {
        "users": users,
        "spawn_rate": spawn_rate,
        "duration": duration,
        "mode": mode,  # type: ignore[arg-type]
    }
    if mode == "ramp":
        kwargs["ramp_config"] = test_config.get("ramp_config") or {}
    elif mode == "peak":
        kwargs["peak_config"] = test_config.get("peak_config") or {}
    elif mode == "custom":
        kwargs["custom_config"] = test_config.get("custom_config") or {}
    return StressTestConfig(**kwargs)


def _summarize_failure_reason(result: Any = None, exc: Exception | None = None) -> str:
    """提取简短、可读的失败原因（截断至 200 字符）."""
    if exc is not None:
        return f"{type(exc).__name__}: {exc}"[:200]
    if result is None:
        return "未知错误"
    err_msg = getattr(result, "error_message", None)
    if err_msg:
        return str(err_msg).strip()[:200]
    for item in getattr(result, "assertion_results", None) or []:
        if not getattr(item, "passed", True):
            msg = getattr(item, "message", None) or (
                f"{getattr(item, 'assertion_type', 'assertion')} 失败"
            )
            return str(msg).strip()[:200]
    resp = getattr(result, "response", None)
    if resp is not None and getattr(resp, "status_code", None) is not None:
        return f"HTTP {resp.status_code}"
    return f"status={getattr(result, 'status', 'failed')}"[:200]


def _evaluate_sla(
    sla_cfg: dict[str, Any] | None,
    p95: float,
    error_rate_pct: float,
    rps: float,
    *,
    total_requests: int | None = None,
    success_requests: int | None = None,
) -> tuple[str | None, dict[str, Any]]:
    """评估 SLA 阈值，返回 (sla_status, sla_details).

    sla_cfg: {response_time_p95: ms, error_rate: 0-1 分数, rps_min: 数值}
    """
    if not sla_cfg:
        return None, {}

    p95_th = sla_cfg.get("response_time_p95")
    err_th = sla_cfg.get("error_rate")
    rps_min = sla_cfg.get("rps_min")

    details: dict[str, Any] = {}
    checks: list[str] = []  # 各项状态：pass/fail/warning

    all_failed = (
        error_rate_pct >= 100.0
        or (
            success_requests is not None
            and total_requests is not None
            and total_requests > 0
            and success_requests == 0
        )
    )
    if total_requests == 0:
        checks.append("fail")
        details["availability"] = {
            "threshold": "> 0 requests",
            "actual": 0,
            "status": "fail",
            "reason": "未完成任何有效请求",
        }
    elif all_failed:
        checks.append("fail")
        details["availability"] = {
            "threshold": "success_requests > 0",
            "actual": 0,
            "status": "fail",
            "reason": "全部请求失败（100% 错误率）",
        }

    if p95_th is not None:
        p95_th = float(p95_th)
        val = p95
        status = "pass"
        if val > p95_th:
            status = "fail"
        elif p95_th > 0 and val > 0.9 * p95_th:
            status = "warning"
        p95_entry: dict[str, Any] = {
            "threshold": p95_th,
            "actual": round(val, 2),
            "status": status,
        }
        if all_failed:
            p95_entry["note"] = "仅含失败请求耗时"
        checks.append(status)
        details["response_time_p95"] = p95_entry

    if err_th is not None:
        err_th = float(err_th)
        # error_rate_pct 后端存储为百分数（0-100），阈值 err_th 为 0-1 分数
        actual_frac = error_rate_pct / 100.0
        status = "pass"
        if actual_frac > err_th:
            status = "fail"
        elif err_th > 0 and actual_frac > 0.9 * err_th:
            status = "warning"
        checks.append(status)
        details["error_rate"] = {
            "threshold": err_th, "actual": round(actual_frac, 4), "status": status,
        }
    elif error_rate_pct > 0:
        checks.append("fail")
        details["error_rate"] = {
            "threshold": 0.0,
            "actual": round(error_rate_pct / 100.0, 4),
            "status": "fail",
            "note": "未配置 error_rate 阈值时默认不允许错误",
        }

    if rps_min is not None:
        rps_min = float(rps_min)
        status = "pass"
        if rps < rps_min:
            status = "fail"
        elif rps_min > 0 and rps < 1.1 * rps_min:
            status = "warning"
        checks.append(status)
        details["rps_min"] = {
            "threshold": rps_min, "actual": round(rps, 2), "status": status,
        }

    if not checks:
        return None, {}

    if "fail" in checks:
        overall = "failed"
    elif "warning" in checks:
        overall = "warning"
    else:
        overall = "passed"
    return overall, details


def execute_performance_test(test_id: str, run_id: str | None = None) -> str:
    """在调用方线程中执行压测（建议由后台线程调用）。

    返回 run_id。执行过程中更新 perf_realtime 内存存储；结束后持久化结果与监控指标。
    """
    if run_id is None:
        run_id = str(_uuid.uuid4())
    perf_realtime.init_run(test_id, run_id)

    db: Session = SessionLocal()
    try:
        test = db.get(PerformanceTest, test_id)
        if not test:
            perf_realtime.set_status(test_id, "failed", error="压测场景不存在")
            return run_id

        test_config = test.config or {}
        mode = str(test_config.get("mode", "steady") or "steady")
        stress_config = _build_stress_config(test_config)
        stages = LocustRunner().compute_stages(stress_config)

        # 限制总时长不超过 600s，防止资源耗尽
        capped_stages: list[dict[str, Any]] = []
        total_dur = 0
        for s in stages:
            remaining = 600 - total_dur
            if remaining <= 0:
                break
            d = max(1, min(int(s["duration"]), remaining))
            u = max(0, min(int(s["users"]), MAX_CONCURRENT_USERS))
            capped_stages.append({
                "duration": d, "users": u,
                "spawn_rate": float(s.get("spawn_rate", stress_config.spawn_rate) or 1),
            })
            total_dur += d

        # 获取关联用例
        case_ids = test.case_ids or []
        if not case_ids:
            test.status = "failed"
            db.commit()
            perf_realtime.set_status(test_id, "failed", error="没有关联的测试用例")
            return run_id
        cases: list[TestCase] = [c for c in (db.get(TestCase, cid) for cid in case_ids) if c]
        if not cases:
            test.status = "failed"
            db.commit()
            perf_realtime.set_status(test_id, "failed", error="关联的测试用例均不存在")
            return run_id

        from app.services.execution.variables import (
            load_case_variables,
            load_environment_context,
        )

        env_override_id = test_config.get("environment_id")
        allow_private_any = False
        request_defs = []
        for c in cases:
            case_vars = load_case_variables(db, c)
            env_vars, env_cookies, env_base_url, env_allow_private = (
                load_environment_context(db, c, environment_override_id=env_override_id)
            )
            if env_vars:
                case_vars.update(env_vars)
            allow_private_any = allow_private_any or bool(env_allow_private)
            request_defs.append(
                (
                    _build_request_def_from_case(
                        c,
                        base_url=env_base_url,
                        cookies=env_cookies,
                        variables=case_vars,
                    ),
                    [
                        {
                            "assertion_type": a.assertion_type,
                            "expression": a.expression,
                            "operator": a.operator,
                            "expected": a.expected,
                            "priority": a.priority,
                            "order": a.order,
                        }
                        for a in sorted(c.assertions, key=lambda x: x.order)
                    ],
                    c.id,
                    c.title,
                    case_vars,
                    bool(env_allow_private),
                )
            )

        # 更新状态为 running
        test.status = "running"
        db.commit()

        # 共享计数器（线程安全，限制采样内存上限）
        lock = threading.Lock()
        all_response_times: deque[float] = deque(maxlen=10000)
        success_response_times: deque[float] = deque(maxlen=10000)
        recent_times: deque[float] = deque(maxlen=500)
        counters = {"success": 0, "fail": 0}
        detail_stats: dict[str, Any] = {}
        for _, _, cid, title, _vars, _allow_priv in request_defs:
            detail_stats[cid] = {
                "title": title, "count": 0, "success": 0, "fail": 0,
                "rt_sum": 0.0, "rt_count": 0, "rt_min": None, "rt_max": None,
                "error_reasons": {}, "last_error": None,
            }

        from test_engine.executor import TestCaseExecutor
        from test_engine.request_builder import RequestBuilder

        from app.config import get_settings
        from app.services.security.url_policy import build_url_policy

        max_resp_size = get_settings().URL_MAX_RESPONSE_SIZE
        executors = {
            False: TestCaseExecutor(
                request_builder=RequestBuilder(
                    url_policy=build_url_policy(False),
                    max_response_size=max_resp_size,
                )
            ),
            True: TestCaseExecutor(
                request_builder=RequestBuilder(
                    url_policy=build_url_policy(True),
                    max_response_size=max_resp_size,
                )
            ),
        }

        stop_event = threading.Event()
        active_workers = 0

        def _record_error_reason(st: dict[str, Any], reason: str) -> None:
            reasons = st["error_reasons"]
            if reason in reasons:
                reasons[reason] += 1
            elif len(reasons) < 20:
                reasons[reason] = 1
            st["last_error"] = reason

        def _worker(user_index: int, deadline_ts: float, overall_ts: float) -> None:
            """单个虚拟用户在当前阶段内循环执行用例（连续失败时指数退避）。"""
            nonlocal active_workers
            idx = user_index % len(request_defs)
            effective_deadline = min(deadline_ts, overall_ts)
            consecutive_failures = 0
            with lock:
                active_workers += 1
            try:
                while not stop_event.is_set() and time.perf_counter() < effective_deadline:
                    req_def, assertions, cid, _title, case_vars, allow_priv = request_defs[idx]
                    req_copy = req_def.model_copy(deep=True)
                    remaining_for_req = effective_deadline - time.perf_counter()
                    req_copy.timeout = min(
                        float(req_copy.timeout or 30.0),
                        max(2.0, remaining_for_req + 1.0),
                    )
                    failed_this_iter = False
                    try:
                        result = executors[allow_priv].execute(
                            request_def=req_copy,
                            assertions=assertions,
                            variables=case_vars,
                        )
                        rt = _seconds_to_milliseconds(result.duration)
                        with lock:
                            all_response_times.append(rt)
                            recent_times.append(rt)
                            st = detail_stats[cid]
                            if result.status == "passed":
                                counters["success"] += 1
                                st["success"] += 1
                                success_response_times.append(rt)
                            else:
                                failed_this_iter = True
                                counters["fail"] += 1
                                st["fail"] += 1
                                _record_error_reason(st, _summarize_failure_reason(result=result))
                            st["count"] += 1
                            st["rt_sum"] += rt
                            st["rt_count"] += 1
                            st["rt_min"] = rt if st["rt_min"] is None else min(st["rt_min"], rt)
                            st["rt_max"] = rt if st["rt_max"] is None else max(st["rt_max"], rt)
                    except Exception as exc:
                        failed_this_iter = True
                        with lock:
                            counters["fail"] += 1
                            st = detail_stats[cid]
                            st["count"] += 1
                            st["fail"] += 1
                            _record_error_reason(st, _summarize_failure_reason(exc=exc))
                    if failed_this_iter:
                        consecutive_failures += 1
                        backoff = min(
                            ERROR_BACKOFF_INITIAL_SECONDS * (2 ** min(consecutive_failures - 1, 6)),
                            ERROR_BACKOFF_MAX_SECONDS,
                        )
                        remaining = effective_deadline - time.perf_counter()
                        if remaining > 0:
                            stop_event.wait(min(backoff, remaining))
                    else:
                        consecutive_failures = 0
                    idx = (idx + 1) % len(request_defs)
            finally:
                with lock:
                    active_workers -= 1

        # 启动服务器监控
        monitor = ServerMonitor(test_id, run_id)
        monitor.start()

        # 实时快照采集线程（在启动工作线程前建立基准时间戳）
        snapshot_stop = threading.Event()
        prev_total = 0
        start_ts = time.perf_counter()
        overall_deadline = start_ts + total_dur

        def _snapshot_loop() -> None:
            nonlocal prev_total
            # 首次采样稍微延后 0.2s，以便对齐每秒 spawn 批次并避开初始化瞬间
            if snapshot_stop.wait(0.2):
                return
            while not snapshot_stop.is_set():
                with lock:
                    total = counters["success"] + counters["fail"]
                    fail = counters["fail"]
                    rt_avg = (sum(recent_times) / len(recent_times)) if recent_times else 0.0
                    live_users = active_workers
                rps_inst = total - prev_total
                prev_total = total
                elapsed = time.perf_counter() - start_ts
                err_rate = (fail / total * 100.0) if total > 0 else 0.0
                perf_realtime.append_snapshot(test_id, {
                    "t": round(elapsed, 2),
                    "rps": rps_inst,
                    "avg_rt": round(rt_avg, 2),
                    "error_rate": round(err_rate, 2),
                    "active_users": live_users,
                    "total_requests": total,
                    "fail_requests": fail,
                })
                snapshot_stop.wait(1.0)

        snap_thread = threading.Thread(target=_snapshot_loop, daemon=True)
        snap_thread.start()

        # 按 stages 顺序执行
        try:
            for stage in capped_stages:
                if time.perf_counter() >= overall_deadline:
                    break
                stage_users = stage["users"]
                stage_duration = stage["duration"]
                stage_spawn = max(0.01, float(stage["spawn_rate"] or 1.0))
                if stage_users <= 0:
                    # 峰值下降阶段：无活跃用户，仅等待
                    wait_idle = min(stage_duration, max(0.0, overall_deadline - time.perf_counter()))
                    if wait_idle > 0:
                        stop_event.wait(wait_idle)
                    continue
                max_workers = max(1, stage_users)
                stage_deadline = min(time.perf_counter() + stage_duration, overall_deadline)
                if stage_spawn >= 1.0:
                    batch_size = max(1, int(stage_spawn))
                    spawn_interval = 1.0
                else:
                    batch_size = 1
                    spawn_interval = 1.0 / stage_spawn
                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    spawned = 0
                    futures = []
                    while spawned < stage_users and time.perf_counter() < stage_deadline:
                        batch = min(batch_size, stage_users - spawned)
                        for _ in range(batch):
                            futures.append(
                                pool.submit(_worker, spawned, stage_deadline, overall_deadline)
                            )
                            spawned += 1
                        if spawned < stage_users:
                            wait_s = min(
                                spawn_interval,
                                max(0.0, stage_deadline - time.perf_counter()),
                            )
                            if wait_s <= 0:
                                break
                            stop_event.wait(wait_s)
                    for fut in futures:
                        try:
                            fut.result()
                        except Exception:
                            logger.exception("压测 worker 线程异常退出 (test_id=%s)", test_id)
                            with lock:
                                counters["fail"] += 1
        except Exception:
            logger.exception("压测阶段执行异常 (test_id=%s)", test_id)
        finally:
            stop_event.set()
            snapshot_stop.set()
            snap_thread.join(timeout=2.0)
            monitor.stop()

        elapsed = time.perf_counter() - start_ts

        # 计算统计指标
        with lock:
            all_success = counters["success"]
            all_fail = counters["fail"]
            local_times = list(all_response_times)
            local_success_times = list(success_response_times)

        total_requests = all_success + all_fail
        sorted_times = sorted(local_times)
        avg_rt = (sum(local_times) / len(local_times)) if local_times else 0.0
        min_rt = sorted_times[0] if sorted_times else 0.0
        max_rt = sorted_times[-1] if sorted_times else 0.0
        p50 = _percentile(sorted_times, 50)
        p90 = _percentile(sorted_times, 90)
        p95 = _percentile(sorted_times, 95)
        p99 = _percentile(sorted_times, 99)
        sla_p95 = _percentile(sorted(local_success_times), 95) if local_success_times else p95
        rps = (total_requests / elapsed) if elapsed > 0 else 0.0
        error_rate = (all_fail / total_requests * 100.0) if total_requests > 0 else 0.0

        # 聚合 detail（基于流式统计，避免保存全量响应时间列表）
        detail_output: dict[str, Any] = {}
        for cid, stats in detail_stats.items():
            rt_count = int(stats.get("rt_count") or 0)
            c_count = int(stats.get("count") or 0)
            c_fail = int(stats.get("fail") or 0)
            top_reasons = [
                {"reason": reason, "count": cnt}
                for reason, cnt in sorted(
                    (stats.get("error_reasons") or {}).items(),
                    key=lambda kv: kv[1],
                    reverse=True,
                )[:10]
            ]
            detail_output[cid] = {
                "title": stats.get("title", ""),
                "count": c_count,
                "success": stats.get("success", 0),
                "fail": c_fail,
                "error_rate": round((c_fail / c_count * 100.0) if c_count > 0 else 0.0, 2),
                "avg_response_time": (stats.get("rt_sum", 0.0) / rt_count) if rt_count else 0.0,
                "min_response_time": stats["rt_min"] if stats["rt_min"] is not None else 0.0,
                "max_response_time": stats["rt_max"] if stats["rt_max"] is not None else 0.0,
                "error_reasons": top_reasons,
                "last_error": stats.get("last_error"),
            }

        # SLA 评估（功能16）
        sla_cfg = test_config.get("sla") if isinstance(test_config.get("sla"), dict) else None
        sla_status, sla_details = _evaluate_sla(
            sla_cfg,
            sla_p95,
            error_rate,
            rps,
            total_requests=total_requests,
            success_requests=all_success,
        )

        result = PerformanceResult(
            test_id=test_id,
            run_id=run_id,
            total_requests=total_requests,
            success_requests=all_success,
            fail_requests=all_fail,
            avg_response_time=round(avg_rt, 4),
            min_response_time=round(min_rt, 4),
            max_response_time=round(max_rt, 4),
            p50=round(p50, 4),
            p90=round(p90, 4),
            p95=round(p95, 4),
            p99=round(p99, 4),
            rps=round(rps, 2),
            error_rate=round(error_rate, 2),
            duration=round(elapsed, 2),
            detail=detail_output,
            sla_status=sla_status,
            sla_details=sla_details,
            mode=mode,
        )
        db.add(result)
        db.flush()  # 获取 result.id

        # 持久化服务器监控指标（功能15）
        for sample in monitor.samples:
            db.add(PerfMetric(
                test_id=test_id,
                run_id=run_id,
                result_id=result.id,
                elapsed=sample["elapsed"],
                cpu=sample["cpu"],
                memory=sample["memory"],
                disk_read=sample["disk_read"],
                disk_write=sample["disk_write"],
                net_sent=sample["net_sent"],
                net_recv=sample["net_recv"],
            ))

        # 更新压测场景状态：无请求或 100% 失败诚实标记为 failed
        test.status = "completed" if all_success > 0 else "failed"
        test.last_run_at = datetime.now()
        db.commit()
        db.refresh(result)

        perf_realtime.set_status(test_id, "completed", result_id=result.id)
        return run_id
    except BaseException as exc:  # noqa: BLE001
        with suppress(Exception):
            db.rollback()
        try:
            test = db.get(PerformanceTest, test_id)
            if test:
                test.status = "failed"
                db.commit()
        except Exception:
            pass
        perf_realtime.set_status(test_id, "failed", error=str(exc))
        if not isinstance(exc, Exception):
            raise
        return run_id
    finally:
        db.close()


def run_in_background(test_id: str) -> str:
    """在后台守护线程中启动压测，立即返回 run_id。"""
    run_id = str(_uuid.uuid4())
    perf_realtime.init_run(test_id, run_id)

    def _bg() -> None:
        try:
            execute_performance_test(test_id, run_id=run_id)
        except Exception as exc:  # noqa: BLE001
            perf_realtime.set_status(test_id, "failed", error=str(exc))

    thread = threading.Thread(target=_bg, daemon=True)
    thread.start()
    return run_id
