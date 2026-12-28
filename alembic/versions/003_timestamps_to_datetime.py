"""Float 时间戳 → DateTime(timezone=True)

将所有 Float 时间戳字段迁移为 DateTime，支持时区感知。

Revision ID: 003_timestamps_to_datetime
Revises: 002_add_missing_tables
Create Date: 2026-06-06

"""

from collections.abc import Sequence
from typing import Union

import sqlalchemy as sa

from alembic import op

revision: str = "003_timestamps_to_datetime"
down_revision: Union[str, None] = "002_add_missing_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """将 Float 时间戳转换为 DateTime（timezone=True）"""
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        columns_by_table = [
            ("users", [("created_at", False, False), ("last_login_at", True, True)]),
            ("chat_histories", [("created_at", False, False), ("updated_at", False, False)]),
            ("audit_logs", [("timestamp", False, False)]),
            ("feedbacks", [("created_at", False, False)]),
            ("prompt_versions", [("created_at", False, False)]),
        ]
        for table, cols in columns_by_table:
            with op.batch_alter_table(table) as batch_op:
                for column, nullable, drop_default in cols:
                    batch_op.alter_column(
                        column,
                        existing_type=sa.Float(),
                        type_=sa.DateTime(timezone=True),
                        existing_nullable=nullable,
                        nullable=nullable,
                        server_default=None if drop_default else None,
                    )
        return

    # ── users 表 ──
    # last_login_at 在 001 中带 Float server_default='0.0'；Postgres 无法把该
    # default 自动 cast 到 timestamptz，必须先 DROP DEFAULT 再改类型。
    # ORM 侧使用 Python default（_utcnow），不需要 server default。
    op.alter_column("users", "last_login_at", server_default=None)
    op.alter_column(
        "users",
        "created_at",
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="TO_TIMESTAMP(created_at)",
    )
    op.alter_column(
        "users",
        "last_login_at",
        type_=sa.DateTime(timezone=True),
        existing_nullable=True,
        postgresql_using="TO_TIMESTAMP(last_login_at)",
    )

    # ── chat_histories 表 ──
    op.alter_column(
        "chat_histories",
        "created_at",
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="TO_TIMESTAMP(created_at)",
    )
    op.alter_column(
        "chat_histories",
        "updated_at",
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="TO_TIMESTAMP(updated_at)",
    )

    # ── audit_logs 表 ──
    op.alter_column(
        "audit_logs",
        "timestamp",
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="TO_TIMESTAMP(timestamp)",
    )

    # ── feedbacks 表 ──
    op.alter_column(
        "feedbacks",
        "created_at",
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="TO_TIMESTAMP(created_at)",
    )

    # ── prompt_versions 表 ──
    op.alter_column(
        "prompt_versions",
        "created_at",
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="TO_TIMESTAMP(created_at)",
    )


def downgrade() -> None:
    """回退：DateTime → Float"""
    for table, column in [
        ("users", "created_at"),
        ("users", "last_login_at"),
        ("chat_histories", "created_at"),
        ("chat_histories", "updated_at"),
        ("audit_logs", "timestamp"),
        ("feedbacks", "created_at"),
        ("prompt_versions", "created_at"),
    ]:
        op.alter_column(
            table,
            column,
            type_=sa.Float(),
            existing_nullable=False,
            postgresql_using=f"EXTRACT(EPOCH FROM {column})",
        )
