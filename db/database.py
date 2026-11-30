"""
数据库连接管理（开发/测试 SQLite；生产 PostgreSQL）
支持：
- SQLAlchemy 引擎和 Session 工厂
- 数据库初始化（创建表）
- 会话上下文管理
- 自动检测 PostgreSQL / SQLite
"""

import os
from urllib.parse import urlparse

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from core.logger import get_logger

from .database_config import database_engine_options, resolve_database_url
from .models import Base

logger = get_logger("db")

# ===== 数据库 URL 解析 =====
# 优先使用 config.DATABASE_URL（环境变量 DATABASE_URL），为空则回退 SQLite
try:
    from core.config import (
        DATABASE_CONNECT_TIMEOUT as _DATABASE_CONNECT_TIMEOUT,
    )
    from core.config import (
        DATABASE_MAX_OVERFLOW as _DATABASE_MAX_OVERFLOW,
    )
    from core.config import (
        DATABASE_POOL_RECYCLE as _DATABASE_POOL_RECYCLE,
    )
    from core.config import (
        DATABASE_POOL_SIZE as _DATABASE_POOL_SIZE,
    )
    from core.config import (
        DATABASE_POOL_TIMEOUT as _DATABASE_POOL_TIMEOUT,
    )
    from core.config import (
        DATABASE_URL as _CFG_DATABASE_URL,
    )
    from core.config import (
        DEV_MODE as _DEV_MODE,
    )
    from core.config import (
        ConfigurationError as _ConfigurationError,
    )
except ImportError:

    class _ConfigurationError(RuntimeError):
        pass

    _CFG_DATABASE_URL = os.getenv("DATABASE_URL", "")
    _DEV_MODE = os.getenv("DEV_MODE", "").lower() == "true"
    _DATABASE_POOL_SIZE = 4
    _DATABASE_MAX_OVERFLOW = 2
    _DATABASE_POOL_TIMEOUT = 5.0
    _DATABASE_POOL_RECYCLE = 1800
    _DATABASE_CONNECT_TIMEOUT = 5

_DB_DIR = os.getenv("DB_DIR", "data")
_DB_PATH = os.getenv("DB_PATH", os.path.join(_DB_DIR, "csai.db"))

# 先解析并校验方言；生产配置错误绝不悄悄退回 SQLite。
try:
    DATABASE_URL, _DB_TYPE = resolve_database_url(
        _CFG_DATABASE_URL,
        dev_mode=_DEV_MODE,
        db_path=_DB_PATH,
    )
except ValueError as exc:
    raise _ConfigurationError(str(exc)) from exc

_is_postgresql = _DB_TYPE == "postgresql"

if _is_postgresql:
    logger.info("使用 PostgreSQL 数据库")
else:
    # 确保数据库目录存在（引擎创建前必须就绪）
    sqlite_database = make_url(DATABASE_URL).database
    if sqlite_database and sqlite_database != ":memory:":
        os.makedirs(os.path.dirname(sqlite_database) or ".", exist_ok=True)
    logger.info(f"使用 SQLite 数据库: {_DB_PATH}")

# ===== 引擎创建 =====
engine = create_engine(
    DATABASE_URL,
    echo=False,
    **database_engine_options(
        _DB_TYPE,
        pool_size=_DATABASE_POOL_SIZE,
        max_overflow=_DATABASE_MAX_OVERFLOW,
        pool_timeout=_DATABASE_POOL_TIMEOUT,
        pool_recycle=_DATABASE_POOL_RECYCLE,
        connect_timeout=_DATABASE_CONNECT_TIMEOUT,
    ),
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db():
    """Upgrade with Alembic; only development may fall back to ``create_all``."""
    if not _is_postgresql:
        os.makedirs(_DB_DIR, exist_ok=True)
        # v4.1: SQLite WAL 模式提升并发写入性能
        try:
            from sqlalchemy import text

            with engine.connect() as conn:
                conn.execute(text("PRAGMA journal_mode=WAL"))
                conn.execute(text("PRAGMA synchronous=NORMAL"))
                conn.commit()
            logger.info("SQLite WAL 模式已启用")
        except Exception as e:
            logger.warning(f"SQLite WAL 模式启用失败: {e}")

    _alembic_ok = False
    try:
        from alembic.config import Config as AlembicConfig

        from alembic import command as alembic_command

        # 优先使用配置的 alembic.ini 路径
        try:
            from core.config import ALEMBIC_CONFIG_PATH as _alembic_cfg
        except ImportError:
            _alembic_cfg = os.getenv("ALEMBIC_CONFIG_PATH", "alembic.ini")

        alembic_cfg_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), _alembic_cfg)

        if os.path.exists(alembic_cfg_path):
            # 设置 DATABASE_URL 环境变量供 alembic 读取
            os.environ["DATABASE_URL"] = DATABASE_URL

            alembic_cfg = AlembicConfig(alembic_cfg_path)
            alembic_cfg.set_main_option("sqlalchemy.url", DATABASE_URL)
            alembic_command.upgrade(alembic_cfg, "head")
            _alembic_ok = True
            logger.info(f"数据库迁移完成（alembic upgrade head）: {_DB_TYPE}")
    except Exception as e:
        if not _DEV_MODE:
            logger.error(
                "生产模式数据库迁移失败，拒绝回退 create_all（异常类型：%s）",
                type(e).__name__,
            )
            raise _ConfigurationError(
                "数据库迁移失败：生产模式下不会回退到 create_all，请修复 Alembic 环境后重试"
            ) from None
        logger.warning("alembic 迁移失败，回退到 create_all（异常类型：%s）", type(e).__name__)

    if not _alembic_ok:
        if not _DEV_MODE:
            raise _ConfigurationError("数据库迁移配置不可用：生产模式拒绝回退到 create_all")
        Base.metadata.create_all(bind=engine)
        logger.info(f"数据库初始化完成（create_all）: {_DB_TYPE}")


def get_db():
    """FastAPI 依赖注入：获取数据库会话（v5.1: 异常时自动 rollback）"""
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_db_session() -> Session:
    """手动获取数据库会话（非 FastAPI 上下文使用）"""
    return SessionLocal()


def get_database_info() -> dict:
    """返回当前数据库类型和连接信息（不暴露密码）"""
    parsed = urlparse(DATABASE_URL)
    info = {
        "db_type": _DB_TYPE,
        "driver": parsed.scheme,
        "host": parsed.hostname or "",
        "port": parsed.port or (5432 if _is_postgresql else None),
        "database": (parsed.path.lstrip("/") if _is_postgresql else _DB_PATH),
        "pool_size": _DATABASE_POOL_SIZE if _is_postgresql else None,
        "max_overflow": _DATABASE_MAX_OVERFLOW if _is_postgresql else None,
    }
    return info
