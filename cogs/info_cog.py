import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands
from database import DB_PATH


class InfoCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @app_commands.command(
        name="랭킹",
        description="현재 기여도 순위를 조회합니다.",
    )
    async def ranking(self, interaction: discord.Interaction) -> None:
        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                """
                SELECT user_id, nickname, total_score
                FROM user_scores
                WHERE total_score > 0
                ORDER BY total_score DESC, user_id ASC
                """
            ) as cur:
                rows = await cur.fetchall()

        if not rows:
            await interaction.response.send_message(
                "현재 집계된 기여도 랭킹이 없습니다.",
                ephemeral=True,
            )
            return

        medals = {1: "🥇", 2: "🥈", 3: "🥉"}
        lines = ["🏆 **현재 기여도 랭킹**"]
        for idx, (_, nickname, score) in enumerate(rows, start=1):
            prefix = medals.get(idx, f"**{idx}.**")
            lines.append(f"{prefix} **{nickname}** — `{score}점`")

        await interaction.response.send_message("\n".join(lines))

    @app_commands.command(
        name="내정보",
        description="현재 회차 기준 사유별 기여도와 총합 기여도를 확인합니다.",
    )
    async def my_info(self, interaction: discord.Interaction) -> None:
        user = interaction.user
        member = (
            interaction.guild.get_member(user.id)
            if interaction.guild is not None
            else None
        )
        display_name = member.display_name if member is not None else user.display_name

        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT MAX(created_at) FROM distribution_logs"
            ) as dist_cur:
                dist_row = await dist_cur.fetchone()
                last_dist_at = dist_row[0] if dist_row and dist_row[0] else None

            if last_dist_at:
                async with db.execute(
                    """
                    SELECT reason, SUM(delta) AS reason_score
                    FROM contribution_logs
                    WHERE user_id = ? AND created_at > ?
                    GROUP BY reason
                    HAVING SUM(delta) != 0
                    ORDER BY reason_score DESC, reason ASC
                    """,
                    (user.id, last_dist_at),
                ) as cur:
                    rows = await cur.fetchall()
            else:
                async with db.execute(
                    """
                    SELECT reason, SUM(delta) AS reason_score
                    FROM contribution_logs
                    WHERE user_id = ?
                    GROUP BY reason
                    HAVING SUM(delta) != 0
                    ORDER BY reason_score DESC, reason ASC
                    """,
                    (user.id,),
                ) as cur:
                    rows = await cur.fetchall()

        lines = [f"**{display_name}님의 기여도**"]
        total_score = 0

        for reason, reason_score in rows:
            lines.append(f"{reason}: {reason_score}점")
            total_score += reason_score

        lines.append(f"총합 기여도: {total_score}점")

        await interaction.response.send_message("\n".join(lines))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(InfoCog(bot))