#!/usr/bin/env python3
"""每天定时刷新 AIRETEST 工作空间变量 epToken。

接口: swgd-imap-auth 的 getRefreshToken（POST JSON: loginId + password）。
成功后把 data.refreshToken 写回 SQLite 的 global_variables.value。

配置来自 .env.integration.local（该文件被 .gitignore 忽略，禁止入仓）:
  EPTOKEN_REFRESH_URL   getRefreshToken 接口地址
  EPTOKEN_LOGIN_ID      登录账号
  EPTOKEN_PASSWORD      登录密码
  EPTOKEN_VAR_ID        要更新的 global_variables.id（可选）
  EPTOKEN_VAR_NAME      找不到 VAR_ID 时按名称查找，默认 epToken
  EPTOKEN_PROJECT_ID    按名称查找时限定项目（可选）

由 Windows 计划任务 AIRETEST-epTokenRefresh 每天 09:00 调用
（见 scripts/register-ep-token-refresh.ps1）。

用法:
  python scripts/refresh_ep_token.py [--dry-run] [--env-file PATH] [--db PATH]

退出码: 0 成功；1 失败（日志 .runtime/logs/ep-token-refresh.log 只记指纹，不记令牌明文）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ENV_FILE = ROOT / ".env.integration.local"
DEFAULT_LOG_FILE = ROOT / ".runtime" / "logs" / "ep-token-refresh.log"


def load_env(path: Path) -> dict[str, str]:
    """读取 KEY=VALUE 的本地 env 文件（与其它 scripts 保持一致，不依赖 dotenv）。"""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def resolve_db_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()

    env = load_env(ROOT / ".env")
    raw = env.get("DATABASE_URL", "").strip()
    if raw.startswith("sqlite:///"):
        candidate = raw[len("sqlite:///") :]
        path = Path(candidate)
        if not path.is_absolute():
            path = ROOT / path
        return path.resolve()
    return (ROOT / "airetest-lite.db").resolve()


def _extract_token(payload: object) -> str:
    """从 getRefreshToken 的响应体中取出令牌（只认约定的字段）。"""
    if not isinstance(payload, dict):
        raise ValueError("响应不是 JSON 对象")
    data = payload.get("data")
    if isinstance(data, str) and data.strip():
        return data.strip()
    if isinstance(data, dict):
        for key in ("refreshToken", "token", "accessToken"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    raise ValueError("响应中未找到 data.refreshToken")


def _check_business_result(payload: object) -> None:
    if not isinstance(payload, dict):
        raise ValueError("响应不是 JSON 对象")
    flag = payload.get("flag")
    if flag is not None and str(flag).upper() not in ("T", "TRUE", "SUCCESS"):
        raise ValueError(
            "接口返回失败: flag=%s code=%s message=%s"
            % (flag, payload.get("code"), payload.get("message"))
        )
    code = payload.get("code")
    if code is not None and str(code) not in ("200", "0", "0000"):
        raise ValueError(
            "接口返回失败: flag=%s code=%s message=%s"
            % (flag, code, payload.get("message"))
        )


def call_refresh_api(
    url: str, login_id: str, password: str, timeout: float = 20.0, attempts: int = 3
) -> dict:
    """调用 getRefreshToken，带有限重试；返回解析后的 JSON。"""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            response = requests.post(
                url,
                json={"loginId": login_id, "password": password},
                timeout=timeout,
            )
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}")
            payload = response.json()
            _check_business_result(payload)
            _extract_token(payload)
            return payload
        except Exception as exc:  # noqa: BLE001 - 统一转为带重试的失败
            last_error = exc
            if attempt < attempts:
                time.sleep(2 * attempt)
    raise RuntimeError(f"getRefreshToken 连续 {attempts} 次失败: {last_error}")


def _fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:12]


def _find_variable(
    cursor: sqlite3.Cursor, var_id: str, var_name: str, project_id: str
) -> tuple[str, str, str]:
    if var_id:
        row = cursor.execute(
            "SELECT id, name, value FROM global_variables WHERE id = ?", (var_id,)
        ).fetchone()
        if not row:
            raise ValueError(f"global_variables 中不存在 id={var_id}")
        return row[0], row[1], row[2]

    sql = "SELECT id, name, value FROM global_variables WHERE name = ?"
    params: list[str] = [var_name]
    if project_id:
        sql += " AND project_id = ?"
        params.append(project_id)
    row = cursor.execute(sql + " ORDER BY updated_at DESC", params).fetchone()
    if not row:
        raise ValueError(f"global_variables 中不存在 name={var_name}")
    return row[0], row[1], row[2]


def append_log(record: dict) -> None:
    DEFAULT_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    record = dict(record)
    record.setdefault("ts", datetime.now().isoformat(timespec="seconds"))
    with DEFAULT_LOG_FILE.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def refresh(
    env_file: Path, db_path: Path, dry_run: bool = False, timeout: float = 20.0
) -> int:
    started = time.time()
    record: dict = {"action": "refresh_ep_token", "ok": False, "dry_run": dry_run}
    try:
        env = load_env(env_file)
        url = env.get("EPTOKEN_REFRESH_URL", "").strip()
        login_id = env.get("EPTOKEN_LOGIN_ID", "").strip()
        password = env.get("EPTOKEN_PASSWORD", "").strip()
        var_id = env.get("EPTOKEN_VAR_ID", "").strip()
        var_name = env.get("EPTOKEN_VAR_NAME", "epToken").strip() or "epToken"
        project_id = env.get("EPTOKEN_PROJECT_ID", "").strip()
        record["env_file"] = str(env_file)
        record["db_path"] = str(db_path)
        if not (url and login_id and password):
            raise ValueError(
                "缺少 EPTOKEN_REFRESH_URL / EPTOKEN_LOGIN_ID / EPTOKEN_PASSWORD"
            )
        if not db_path.exists():
            raise ValueError(f"数据库不存在: {db_path}")

        payload = call_refresh_api(url, login_id, password, timeout=timeout)
        new_token = _extract_token(payload)

        conn = sqlite3.connect(str(db_path), timeout=30)
        try:
            cursor = conn.cursor()
            found_id, found_name, old_value = _find_variable(
                cursor, var_id, var_name, project_id
            )
            record.update(
                {
                    "variable_id": found_id,
                    "variable_name": found_name,
                    "old_fingerprint": _fingerprint(old_value or ""),
                    "new_fingerprint": _fingerprint(new_token),
                    "changed": old_value != new_token,
                }
            )
            if not dry_run:
                now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                cursor.execute(
                    "UPDATE global_variables SET value = ?, updated_at = ? WHERE id = ?",
                    (new_token, now, found_id),
                )
                conn.commit()
        finally:
            conn.close()

        record.update({"ok": True, "message": "dry-run" if dry_run else "updated"})
        append_log(record)
        print(
            "[epToken-refresh] %s: variable=%s fingerprint=%s -> %s"
            % (
                "DRY-RUN" if dry_run else "OK",
                found_name,
                record.get("old_fingerprint"),
                record.get("new_fingerprint"),
            )
        )
        return 0
    except Exception as exc:  # noqa: BLE001
        record.update(
            {
                "message": str(exc)[:500],
                "elapsed_ms": int((time.time() - started) * 1000),
            }
        )
        append_log(record)
        print(f"[epToken-refresh] FAILED: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="刷新 AIRETEST 的 epToken 工作空间变量")
    parser.add_argument(
        "--env-file", default=str(DEFAULT_ENV_FILE), help="本地 env 配置文件"
    )
    parser.add_argument("--db", default=None, help="SQLite 数据库路径")
    parser.add_argument("--timeout", type=float, default=20.0, help="接口超时秒数")
    parser.add_argument("--dry-run", action="store_true", help="只调用不写数据库")
    args = parser.parse_args(argv)

    return refresh(
        Path(args.env_file).expanduser().resolve(),
        resolve_db_path(args.db),
        dry_run=args.dry_run,
        timeout=args.timeout,
    )


if __name__ == "__main__":
    raise SystemExit(main())
