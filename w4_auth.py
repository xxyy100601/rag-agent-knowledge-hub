"""W4 最简登录：用户表 + 密码哈希（PBKDF2）+ JWT 令牌。

- 密码不存明文：PBKDF2-HMAC-SHA256 + 随机盐（20 万次迭代），校验用 hmac.compare_digest
- 登录成功发一个 JWT（7 天过期），前端放在请求头：Authorization: Bearer <token>
- 数据库：users 表（id / username 唯一 / password_hash / created_at）
- migrate()：幂等地建 users 表，并给 chunks 加 user_id 列（NULL = 公共文档，人人可搜）

用法：
    uv run python w4_auth.py          # 只跑迁移（幂等，可重复执行）
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

import jwt

from w3_pg import conn

ITERATIONS = 200_000
TOKEN_DAYS = 7
USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fa5]{3,32}$")


class AuthError(Exception):
    """带 HTTP 状态码的业务错误，接口层直接转成 HTTPException。"""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _secret() -> str:
    s = os.getenv("SECRET_KEY", "").strip()
    if not s:
        raise RuntimeError("缺少 SECRET_KEY（应写在 .env 里）")
    return s


# ---------- 密码 ----------

def hash_password(password: str) -> str:
    """返回 pbkdf2_sha256$迭代次数$盐$哈希（全是十六进制，存一列 text）。"""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, it, salt, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), int(it))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


# ---------- 令牌 ----------

def make_token(user_id: int, username: str) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "name": username, "iat": now, "exp": now + timedelta(days=TOKEN_DAYS)}
    return jwt.encode(payload, _secret(), algorithm="HS256")


def decode_token(token: str) -> dict | None:
    """验签 + 过期检查；不合格返回 None（不抛异常，调用方统一回 401）。"""
    try:
        return jwt.decode(token, _secret(), algorithms=["HS256"])
    except Exception:
        return None


# ---------- 数据库 ----------

def migrate() -> None:
    """幂等迁移：建 users 表；给 chunks 加 user_id 列；建索引。"""
    with conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id            bigserial PRIMARY KEY,
                username      text NOT NULL UNIQUE,
                password_hash text NOT NULL,
                created_at    timestamptz NOT NULL DEFAULT now()
            )
            """
        )
        c.execute("ALTER TABLE chunks ADD COLUMN IF NOT EXISTS user_id bigint")
        c.execute("CREATE INDEX IF NOT EXISTS chunks_user_idx ON chunks (user_id)")
    print("[OK] users 表就绪；chunks.user_id 列就绪（NULL = 公共文档）")


def register(username: str, password: str) -> dict:
    """注册并直接登录：校验格式 → 查重 → 存哈希 → 发 token。"""
    username = (username or "").strip()
    if not USERNAME_RE.match(username):
        raise AuthError(400, "用户名需 3–32 位，只允许字母、数字、下划线、中文")
    if not (6 <= len(password or "") <= 64):
        raise AuthError(400, "密码长度需 6–64 位")

    with conn() as c:
        exists = c.execute("SELECT 1 FROM users WHERE username = %s", (username,)).fetchone()
        if exists:
            raise AuthError(409, "用户名已被注册，换一个或直接登录")
        row = c.execute(
            "INSERT INTO users (username, password_hash) VALUES (%s, %s) RETURNING id",
            (username, hash_password(password)),
        ).fetchone()
    uid = row[0]
    return {"token": make_token(uid, username), "username": username, "user_id": uid}


def login(username: str, password: str) -> dict:
    """用户名 + 密码 → token。用户名不存在和密码不对给同一句话，不泄露谁注册过。"""
    username = (username or "").strip()
    with conn() as c:
        row = c.execute(
            "SELECT id, password_hash FROM users WHERE username = %s", (username,)
        ).fetchone()
    if not row or not verify_password(password or "", row[1]):
        raise AuthError(401, "用户名或密码错误")
    return {"token": make_token(row[0], username), "username": username, "user_id": row[0]}


def get_user(user_id: int) -> dict | None:
    with conn() as c:
        row = c.execute("SELECT id, username FROM users WHERE id = %s", (user_id,)).fetchone()
    return {"id": row[0], "username": row[1]} if row else None


if __name__ == "__main__":
    migrate()
