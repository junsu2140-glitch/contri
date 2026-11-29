from pathlib import Path
import aiosqlite

DB_PATH = Path("data/bot.db")


async def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("PRAGMA foreign_keys = ON;")

        # 기여도 사유 목록 (삭제 시 is_active = 0 처리로 기존 로그 보존)
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS reasons (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            )
            """
        )

        # 기여도 변동 이력 (추후 /수정 시 로그 기준 정정 가능)
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS contribution_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                nickname TEXT NOT NULL,
                reason TEXT NOT NULL,
                delta INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT
            )
            """
        )

        # 현재 누적 기여도 (/랭킹 및 /분배 기준, 분배 후 0으로 초기화)
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS user_scores (
                user_id INTEGER PRIMARY KEY,
                nickname TEXT NOT NULL,
                total_score INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """
        )

        # 분배 기록 (입력 사탕 수, 분배상수, 잔여 사탕 수 안내/기록용)
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS distribution_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                input_candy INTEGER NOT NULL,
                total_score_sum INTEGER NOT NULL,
                constant REAL NOT NULL,
                distributed_candy INTEGER NOT NULL,
                leftover_candy INTEGER NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        # 벌꿀 채집 타이머 설정 (재시작 후에도 채널/역할/활성 상태 유지)
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS timer_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                channel_id INTEGER,
                mention_role_id INTEGER,
                is_enabled INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """
        )

        await db.commit()