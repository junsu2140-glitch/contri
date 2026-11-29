import asyncio
import os
from pathlib import Path
from dotenv import load_dotenv
import discord
from discord.ext import commands
from database import init_db

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

INITIAL_COGS = [
    "cogs.reason_cog",
    "cogs.contribution_cog",
    "cogs.info_cog",
    "cogs.timer_cog",
]


class ContributionBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self) -> None:
        await init_db()
        for ext in INITIAL_COGS:
            await self.load_extension(ext)
        await self.tree.sync()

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