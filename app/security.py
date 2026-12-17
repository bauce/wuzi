import hashlib
import os
import secrets
import sys
from getpass import getpass

from sqlalchemy import select

from .db import engine, users


def derive(password, salt):
    return hashlib.scrypt(
        password.encode(),
        salt=bytes.fromhex(salt),
        n=2**15,
        r=8,
        p=2,
        maxmem=64 * 1024 * 1024,
    ).hex()


def create_user(username, password, role):
    if role not in ("admin", "viewer") or len(password) < 12 or not username.strip():
        raise ValueError("使用 admin 或 viewer 角色，密码至少 12 位")
    salt = secrets.token_hex(16)
    with engine.begin() as db:
        db.execute(
            users.insert().values(
                username=username.strip(),
                password=salt + ":" + derive(password, salt),
                role=role,
            )
        )


def ensure_admin_from_env():
    """Create initial admin account from ADMIN_USERNAME/ADMIN_PASSWORD if absent."""
    username = os.getenv("ADMIN_USERNAME", "").strip()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not username or not password:
        return False
    if len(password) < 12:
        raise ValueError("ADMIN_PASSWORD 长度至少 12 位")
    with engine.begin() as db:
        if db.scalar(select(users.c.id).where(users.c.username == username)):
            print(f"管理员账号 {username} 已存在，跳过创建")
            return False
        salt = secrets.token_hex(16)
        db.execute(
            users.insert().values(
                username=username,
                password=salt + ":" + derive(password, salt),
                role="admin",
                name="系统管理员",
                active=True,
            )
        )
        print(f"已创建初始管理员账号 {username}")
        return True


if __name__ == "__main__":
    if "--ensure-admin" in sys.argv[1:]:
        ensure_admin_from_env()
    else:
        create_user(input("用户名："), getpass("密码："), input("角色 admin/viewer："))
