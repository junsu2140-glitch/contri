from datetime import datetime
from typing import Callable, Awaitable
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

async def cog_app_command_error(
    self,
    interaction: discord.Interaction,
    error: app_commands.AppCommandError,
) -> None:
    print(f"[ContributionCog Error] {type(error).__name__}: {error}")
    import traceback
    traceback.print_exception(type(error), error, error.__traceback__)


class AddScoreModal(discord.ui.Modal, title="기여도 추가"):
    def __init__(
        self,
        reasons: list[str],
        on_submit_callback: Callable[
            [discord.Interaction, discord.abc.User, str, int],
            Awaitable[None],
        ],
    ) -> None:
        super().__init__()
        self.on_submit_callback = on_submit_callback

        self.target_select = discord.ui.UserSelect(
            placeholder="점수를 반영할 대상 멤버를 선택하세요",
            min_values=1,
            max_values=1,
        )
        self.reason_select = discord.ui.Select(
            placeholder="기여도 사유를 선택하세요",
            min_values=1,
            max_values=1,
            options=[
                discord.SelectOption(label=reason[:100], value=reason)
                for reason in reasons[:25]
            ],
        )
        self.score_input = discord.ui.TextInput(
            placeholder="예: 3 또는 -1",
            required=True,
            max_length=10,
        )

        self.add_item(discord.ui.Label(text="대상 인원", component=self.target_select))
        self.add_item(discord.ui.Label(text="사유 선택", component=self.reason_select))
        self.add_item(discord.ui.Label(text="점수", component=self.score_input))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        raw_score = self.score_input.value.strip()
        try:
            delta = int(raw_score)
        except ValueError:
            await interaction.response.send_message(
                "점수는 정수로 입력해 주세요. (예: `3`, `-2`)",
                ephemeral=True,
            )
            return

        if delta == 0:
            await interaction.response.send_message(
                "`0`점은 반영할 수 없습니다. 0이 아닌 정수를 입력해 주세요.",
                ephemeral=True,
            )
            return

        selected_user = self.target_select.values[0]
        selected_reason = self.reason_select.values[0]

        await self.on_submit_callback(
            interaction,
            selected_user,
            selected_reason,
            delta,
        )


class ContributionCog(commands.Cog):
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

    async def _get_active_reasons(self) -> list[str]:
        async with aiosqlite.connect(DB_PATH) as db:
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
        return [name for (name,) in rows]

    async def _handle_modal_submit(
        self,
        interaction: discord.Interaction,
        selected_user: discord.abc.User,
        reason: str,
        delta: int,
    ) -> None:
        member = (
            interaction.guild.get_member(selected_user.id)
            if interaction.guild is not None
            else None
        )
        nickname = member.display_name if member is not None else selected_user.display_name
        timestamp = now_str()

        async with aiosqlite.connect(DB_PATH) as db:
            cur = await db.execute(
                """
                INSERT INTO contribution_logs (user_id, nickname, reason, delta, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (selected_user.id, nickname, reason, delta, timestamp),
            )
            log_id = cur.lastrowid

            await db.execute(
                """
                INSERT INTO user_scores (user_id, nickname, total_score, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    nickname = excluded.nickname,
                    total_score = user_scores.total_score + excluded.total_score,
                    updated_at = excluded.updated_at
                """,
                (selected_user.id, nickname, delta, timestamp),
            )

            async with db.execute(
                "SELECT total_score FROM user_scores WHERE user_id = ?",
                (selected_user.id,),
            ) as score_cur:
                score_row = await score_cur.fetchone()
                current_total = score_row[0] if score_row else delta

            await db.commit()

        sign = "+" if delta > 0 else ""
        await interaction.response.send_message(
            f"✅ 기여도가 반영되었습니다! (로그 `#{log_id}`)\n"
            f"• 대상: **{nickname}**\n"
            f"• 사유: **`{reason}`**\n"
            f"• 반영 점수: **`{sign}{delta}점`** (현재 누적 총합: **`{current_total}점`**)",
            ephemeral=False,
        )

    async def log_id_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[int]]:
        query = current.strip()
        async with aiosqlite.connect(DB_PATH) as db:
            if query.isdigit():
                async with db.execute(
                    """
                    SELECT id, nickname, reason, delta
                    FROM contribution_logs
                    WHERE CAST(id AS TEXT) LIKE ?
                    ORDER BY id DESC
                    LIMIT 25
                    """,
                    (f"{query}%",),
                ) as cur:
                    rows = await cur.fetchall()
            else:
                async with db.execute(
                    """
                    SELECT id, nickname, reason, delta
                    FROM contribution_logs
                    ORDER BY id DESC
                    LIMIT 25
                    """
                ) as cur:
                    rows = await cur.fetchall()

        choices: list[app_commands.Choice[int]] = []
        for log_id, nickname, reason, delta in rows:
            sign = "+" if delta > 0 else ""
            label = f"#{log_id} | {nickname} | {reason} ({sign}{delta}점)"
            choices.append(app_commands.Choice(name=label[:100], value=log_id))
        return choices

    async def edit_reason_autocomplete(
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

    @app_commands.command(
        name="추가",
        description="[관리자] 모달에서 대상 인원과 사유를 선택하고 점수를 입력해 기여도를 추가합니다.",
    )
    @app_commands.default_permissions(administrator=True)
    async def add_contribution(self, interaction: discord.Interaction) -> None:
        print("[DEBUG] /추가 호출됨")
        try:
            if not await self._ensure_admin(interaction):
                print("[DEBUG] 관리자 권한 체크 실패")
                return

            reasons = await self._get_active_reasons()
            print(f"[DEBUG] 활성 사유 목록: {reasons}")
            if not reasons:
                await interaction.response.send_message(
                    "등록된 활성 사유가 없습니다. 먼저 `/사유추가`로 사유를 추가해 주세요.",
                    ephemeral=True,
                )
                return

            modal = AddScoreModal(
                reasons=reasons,
                on_submit_callback=self._handle_modal_submit,
            )
            print("[DEBUG] 모달 생성 완료, send_modal 직전")
            await interaction.response.send_modal(modal)
            print("[DEBUG] send_modal 호출 완료")
        except Exception as e:
            print(f"[DEBUG ERROR] {type(e).__name__}: {e}")
            import traceback
            traceback.print_exc()
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    f"모달을 여는 중 오류가 발생했습니다: `{e}`",
                    ephemeral=True,
                )

    @app_commands.command(
        name="수정",
        description="[관리자] 기존 기여도 기록의 점수와 사유를 정정합니다.",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(
        로그_id="수정할 기여도 기록 번호",
        새_점수="변경할 점수 (정수)",
        새_사유="변경할 사유 (생략 시 기존 사유 유지)",
    )
    @app_commands.autocomplete(로그_id=log_id_autocomplete, 새_사유=edit_reason_autocomplete)
    async def edit_contribution(
        self,
        interaction: discord.Interaction,
        로그_id: int,
        새_점수: int,
        새_사유: str | None = None,
    ) -> None:
        if not await self._ensure_admin(interaction):
            return

        if 새_점수 == 0:
            await interaction.response.send_message(
                "점수는 `0`이 아닌 정수로 입력해 주세요.",
                ephemeral=True,
            )
            return

        timestamp = now_str()

        async with aiosqlite.connect(DB_PATH) as db:
            async with db.execute(
                """
                SELECT user_id, nickname, reason, delta
                FROM contribution_logs
                WHERE id = ?
                """,
                (로그_id,),
            ) as cur:
                row = await cur.fetchone()

            if not row:
                await interaction.response.send_message(
                    f"`#{로그_id}`번 기여도 기록을 찾을 수 없습니다.",
                    ephemeral=True,
                )
                return

            user_id, nickname, old_reason, old_delta = row
            final_reason = 새_사유.strip() if (새_사유 and 새_사유.strip()) else old_reason
            diff = 새_점수 - old_delta

            await db.execute(
                """
                UPDATE contribution_logs
                SET reason = ?, delta = ?, updated_at = ?
                WHERE id = ?
                """,
                (final_reason, 새_점수, timestamp, 로그_id),
            )

            await db.execute(
                """
                INSERT INTO user_scores (user_id, nickname, total_score, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    nickname = excluded.nickname,
                    total_score = user_scores.total_score + excluded.total_score,
                    updated_at = excluded.updated_at
                """,
                (user_id, nickname, diff, timestamp),
            )

            async with db.execute(
                "SELECT total_score FROM user_scores WHERE user_id = ?",
                (user_id,),
            ) as score_cur:
                score_row = await score_cur.fetchone()
                current_total = score_row[0] if score_row else diff

            await db.commit()

        await interaction.response.send_message(
            f"✏️ `#{로그_id}`번 기록이 수정되었습니다.\n"
            f"• 대상: **{nickname}**\n"
            f"• 사유: `{old_reason}` → **`{final_reason}`**\n"
            f"• 점수: `{old_delta}점` → **`{새_점수}점`** (누적 총합: **`{current_total}점`**)",
            ephemeral=False,
        )

    @app_commands.command(
        name="분배",
        description="[관리자] 입력한 사탕 수량(이월 포함 총량)을 기여도 비율로 분배하고 기여도를 초기화합니다.",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(
        사탕_수="이번에 분배할 총 사탕 개수 (이전 이월 사탕 포함 수량)"
    )
    async def distribute_candy(
        self,
        interaction: discord.Interaction,
        사탕_수: int,
    ) -> None:
        if not await self._ensure_admin(interaction):
            return

        if 사탕_수 < 0:
            await interaction.response.send_message(
                "사탕 수는 `0` 이상의 정수로 입력해 주세요.",
                ephemeral=True,
            )
            return

        timestamp = now_str()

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
                    "현재 분배할 양수(`> 0`) 기여도가 없습니다.",
                    ephemeral=True,
                )
                return

            total_score_sum = sum(score for _, _, score in rows)
            constant = 사탕_수 / total_score_sum

            payouts: list[tuple[int, str, int, int]] = []
            distributed_total = 0

            for user_id, nickname, score in rows:
                amount = int(score * constant)
                payouts.append((user_id, nickname, score, amount))
                distributed_total += amount

            leftover_candy = 사탕_수 - distributed_total

            await db.execute(
                """
                INSERT INTO distribution_logs (
                    input_candy,
                    total_score_sum,
                    constant,
                    distributed_candy,
                    leftover_candy,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    사탕_수,
                    total_score_sum,
                    constant,
                    distributed_total,
                    leftover_candy,
                    timestamp,
                ),
            )

            await db.execute(
                """
                UPDATE user_scores
                SET total_score = 0, updated_at = ?
                """,
                (timestamp,),
            )

            await db.commit()

        lines = [
            f"🍬 **사탕 분배 완료**",
            f"• 입력 사탕 수(이월 포함 총량): **`{사탕_수}개`**",
            f"• 전체 기여도 합: **`{total_score_sum}점`**",
            f"• 분배상수: **`{constant:.6f}`**",
            f"• 실제 지급 합계: **`{distributed_total}개`**",
            f"• **남은 잔여 사탕(참고 안내용): `{leftover_candy}개`**",
            "",
            "**개인별 지급 내역**",
        ]
        for _, nickname, score, amount in payouts:
            lines.append(f"- **{nickname}** ({score}점): **`{amount}개`**")

        lines.append("\n🔄 모든 인원의 누적 기여도가 `0점`으로 초기화되었습니다.")

        await interaction.response.send_message("\n".join(lines))


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(ContributionCog(bot))