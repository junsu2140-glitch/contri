import asyncio
import os
from pathlib import Path
from dotenv import load_dotenv
import discord
from discord.ext import commands
from database import init_db
from web_server import start_dummy_web_server

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

INITIAL_COGS = [
    "cogs.reason_cog",
    "cogs.contribution_cog",
    "cogs.info_cog",
    "cogs.timer_cog",
]

# 테스트/운영할 디스코드 서버 ID를 환경변수 GUILD_ID로 넣거나 직접 숫자로 지정하세요.
RAW_GUILD_ID = os.getenv("GUILD_ID", "").strip()
TARGET_GUILD_ID: int | None = int(RAW_GUILD_ID) if RAW_GUILD_ID.isdigit() else None


class ContributionBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True
        super().__init__(command_prefix="!", intents=intents)
        self.web_server: asyncio.base_events.Server | None = None

    async def setup_hook(self) -> None:
        self.web_server = await start_dummy_web_server()
        await init_db()
        for ext in INITIAL_COGS:
            await self.load_extension(ext)

        if TARGET_GUILD_ID is not None:
            guild = discord.Object(id=TARGET_GUILD_ID)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            print(f"[SlashSync] 길드({TARGET_GUILD_ID}) 전용 동기화 완료")
        else:
            await self.tree.sync()
            print("[SlashSync] GUILD_ID 미설정으로 글로벌 동기화 수행")

    async def close(self) -> None:
        if self.web_server is not None:
            self.web_server.close()
            await self.web_server.wait_closed()
            self.web_server = None
        await super().close()

    async def on_ready(self) -> None:
        if self.user:
            print(f"로그인 완료: {self.user} (ID: {self.user.id})")


async def main() -> None:
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise RuntimeError(".env 파일에 DISCORD_TOKEN이 설정되지 않았습니다.")

    bot = ContributionBot()
    async with bot:
        await bot.start(token)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n봇을 종료합니다.")
