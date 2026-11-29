from datetime import datetime
import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands
from database import DB_PATH


def now_str() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def is_admin(interaction: discord.Interaction) -> bool:
    return (
        interaction.guild is not None
        and isinstance(interaction.user, discord.Member)
        and interaction.user.guild_permissions.administrator
    )


class ReasonCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _ensure_admin(self, interaction: discord.Interaction) -> bool:
        if not is_admin(interaction):
            await interaction.response.send_message(
                "이 명령어는 **관리자**만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    async def reason_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        query = current.strip()
        async with aiosqlite.connect(DB_PATH) as db:
            if query:
                async with db.execute(
                    """
                    SELECT name
                    FROM reasons
                    WHERE is_active = 1 AND name LIKE ?
                    ORDER BY id ASC
                    LIMIT 25
                    """,
                    (f"%{query}%",),
                ) as cur:
                    rows = await cur.fetchall()
            else:
                async with db.execute(
                    """
                    SELECT name
                    FROM reasons
                    WHERE is_active = 1
                    ORDER BY id ASC
                    LIMIT 25
                    """
                ) as cur:
                    rows = await cur.fetchall()

        return [app_commands.Choice(name=name, value=name) for (name,) in rows]

    @app_commands.command(name="사유추가", description="[관리자] 기여도 모달에서 선택할 새 사유를 추가합니다.")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(사유="추가할 기여도 사유 이름")
    async def add_reason(self, interaction: discord.Interaction, 사유: str) -> None:
        if not await self._ensure_admin(interaction):
            return

        reason_name = 사유.strip()
        if not reason_name:
            await interaction.response.send_message(
                "사유 이름은 비워 둘 수 없습니다.",
                ephemeral=True,
            )
            return

        if len(reason_name) > 50:
            await interaction.response.send_message(
                "사유 이름은 50자 이하로 입력해 주세요.",
                ephemeral=True,
            )
            return

        timestamp = now_str()

        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT id, is_active FROM reasons WHERE name = ?",
                (reason_name,),
            ) as cur:
                existing = await cur.fetchone()

            if existing:
                reason_id, is_active = existing
                if is_active == 1:
                    await interaction.response.send_message(
                        f"이미 등록된 활성 사유입니다: **`{reason_name}`**",
                        ephemeral=True,
                    )
                    return

                await db.execute(
                    "UPDATE reasons SET is_active = 1, created_at = ? WHERE id = ?",
                    (timestamp, reason_id),
                )
                await db.commit()
                await interaction.response.send_message(
                    f"♻️ 이전에 삭제했던 사유를 다시 활성화했습니다: **`{reason_name}`**",
                    ephemeral=True,
                )
                return

            await db.execute(
                """
                INSERT INTO reasons (name, is_active, created_at)
                VALUES (?, 1, ?)
                """,
                (reason_name, timestamp),
            )
            await db.commit()

        await interaction.response.send_message(
            f"✅ 새 사유가 추가되었습니다: **`{reason_name}`**",
            ephemeral=True,
        )

    @app_commands.command(name="사유삭제", description="[관리자] 기존 기여도 사유를 삭제(비활성화)합니다.")
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(사유="삭제할 기여도 사유 이름")
    @app_commands.autocomplete(사유=reason_autocomplete)
    async def delete_reason(self, interaction: discord.Interaction, 사유: str) -> None:
        if not await self._ensure_admin(interaction):
            return

        reason_name = 사유.strip()
        if not reason_name:
            await interaction.response.send_message(
                "삭제할 사유를 선택하거나 입력해 주세요.",
                ephemeral=True,
            )
            return

        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                "SELECT id, is_active FROM reasons WHERE name = ?",
                (reason_name,),
            ) as cur:
                row = await cur.fetchone()

            if not row or row[1] == 0:
                await interaction.response.send_message(
                    f"활성 상태인 **`{reason_name}`** 사유를 찾을 수 없습니다.",
                    ephemeral=True,
                )
                return

            reason_id = row[0]
            await db.execute(
                "UPDATE reasons SET is_active = 0 WHERE id = ?",
                (reason_id,),
            )
            await db.commit()

        await interaction.response.send_message(
            f"🗑️ 사유가 삭제(비활성화)되었습니다: **`{reason_name}`**\n"
            f"*(기존 기여도 기록의 사유는 그대로 유지됩니다.)*",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ReasonCog(bot))