import asyncio
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands
from database import DB_PATH

TIMER_SECONDS = 15 * 60  # 15분 (900초)
STACKS_PER_POINT = 2  # 개인 스택 2회 달성 시 +1점
TIMER_REASON = "벌집캐기"
BUTTON_CUSTOM_ID = "timer_claim_point_button"
KST = ZoneInfo("Asia/Seoul")


def now_kst() -> datetime:
    return datetime.now(KST)


def now_str() -> str:
    return now_kst().isoformat(timespec="seconds")


def format_kst(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S KST")


def is_admin(interaction: discord.Interaction) -> bool:
    return (
        interaction.guild is not None
        and isinstance(interaction.user, discord.Member)
        and interaction.user.guild_permissions.administrator
    )


def build_ready_embed() -> discord.Embed:
    return discord.Embed(
        title="🍯 벌집이 가득 찼어요! 지금 벌꿀을 캐세요",
        description=(
            "선착순으로 아래 버튼을 눌러 벌꿀을 채집하세요!\n"
            "버튼을 누르면 **15분 뒤** 다음 알림이 울립니다."
        ),
        color=discord.Color.gold(),
    )


def build_waiting_embed(next_harvest_at: datetime | None = None) -> discord.Embed:
    desc = "현재 벌꿀이 차오르는 중입니다. 채집 완료 후 **15분** 뒤 알림이 울립니다."
    if next_harvest_at is not None:
        desc += f"\n예상 수확시간: **`{format_kst(next_harvest_at)}`**"
    return discord.Embed(
        title="🍯 벌꿀 숙성 중...",
        description=desc,
        color=discord.Color.blurple(),
    )


def build_completed_embed(
    nickname: str,
    expected_harvest_at: datetime,
    point_awarded: bool,
    new_total: int | None = None,
) -> discord.Embed:
    if point_awarded and new_total is not None:
        desc = (
            f"**{nickname}**님이 가장 먼저 벌집을 캐서 **+1점**을 획득했습니다!\n"
            f"지금부터 **15분 뒤** 다음 멘션 알림이 울립니다."
        )
    else:
        desc = (
            f"**{nickname}**님이 가장 먼저 벌집을 채집했습니다!\n"
            f"지금부터 **15분 뒤** 다음 멘션 알림이 울립니다."
        )

    embed = discord.Embed(
        title="🍯 벌꿀 채집 완료!",
        description=desc,
        color=discord.Color.green(),
    )
    embed.add_field(name="채집 사유", value=f"`{TIMER_REASON}`", inline=True)
    if point_awarded and new_total is not None:
        embed.add_field(name="현재 누적 기여도", value=f"`{new_total}점`", inline=True)
    embed.add_field(
        name="예상 수확시간",
        value=f"`{format_kst(expected_harvest_at)}`",
        inline=False,
    )
    return embed


class TimerClaimView(discord.ui.View):
    def __init__(self, cog: "TimerCog", disabled: bool = True) -> None:
        super().__init__(timeout=None)
        self.cog = cog
        self.claimed = disabled
        self.claim_button.disabled = disabled
        self.claim_button.label = (
            "🍯 벌꿀 채집 완료" if disabled else "🍯 벌꿀 캐기"
        )

    @discord.ui.button(
        label="🍯 벌꿀 캐기",
        style=discord.ButtonStyle.success,
        custom_id=BUTTON_CUSTOM_ID,
    )
    async def claim_button(
        self,
        interaction: discord.Interaction,
        button: discord.ui.Button,
    ) -> None:
        if self.claimed or button.disabled:
            await interaction.response.send_message(
                "🍯 이미 다른 멤버가 벌꿀을 먼저 다 캤어요! 다음 알림을 기다려 주세요.",
                ephemeral=True,
            )
            return

        self.claimed = True
        user_id = interaction.user.id
        nickname = interaction.user.display_name

        # 1) 개인 스택 +1 누적 및 2스택 달성 시 +1점 지급
        point_awarded = False
        new_total: int | None = None
        current_stack = self.cog.user_stacks.get(user_id, 0) + 1

        if current_stack >= STACKS_PER_POINT:
            self.cog.user_stacks[user_id] = 0
            point_awarded = True
            try:
                await self.cog._clear_user_stack(user_id)
                new_total = await self.cog.grant_timer_point(
                    user_id=user_id,
                    nickname=nickname,
                )
            except Exception as e:
                print(f"[TimerCog][ERROR] 점수 지급 실패 ({user_id}): {type(e).__name__}: {e}")
                new_total = 0
        else:
            self.cog.user_stacks[user_id] = current_stack
            try:
                await self.cog._save_user_stack(user_id, current_stack)
            except Exception as e:
                print(f"[TimerCog][ERROR] 개인 스택 저장 실패 ({user_id}): {type(e).__name__}: {e}")

        # 2) 공용 임베드 수정 및 멘션 삭제
        expected_harvest_at = now_kst() + timedelta(seconds=TIMER_SECONDS)
        done_embed = build_completed_embed(
            nickname=nickname,
            expected_harvest_at=expected_harvest_at,
            point_awarded=point_awarded,
            new_total=new_total,
        )
        target_msg = interaction.message or self.cog.harvest_embed_message
        await self.cog._update_harvest_embed(
            embed=done_embed,
            disabled=True,
            message=target_msg,
        )
        await self.cog._clear_mention_message()

        # 3) 개인 안내 응답
        if not interaction.response.is_done():
            if point_awarded:
                await interaction.response.send_message(
                    f"🍯 **{nickname}**님이 벌꿀 채집 **2회**를 달성해 **`{TIMER_REASON}` (+1점)**이 반영되었습니다! (현재 누적: **`{new_total}점`**)",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    f"🍯 **{nickname}**님이 벌꿀을 채집했습니다! (개인 진행도: **`{current_stack}/{STACKS_PER_POINT}`** — 한 번 더 채집하면 **+1점**이 지급됩니다.)",
                    ephemeral=True,
                )

        # 4) 공용 15분 카운트다운 재시작
        try:
            await self.cog.start_countdown()
        except Exception as e:
            print(f"[TimerCog][ERROR] 타이머 재시작 실패: {type(e).__name__}: {e}")


class TimerCog(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.channel_id: int | None = None
        self.mention_role_id: int | None = None
        self.is_enabled: bool = False
        self.user_stacks: dict[int, int] = {}
        self.timer_task: asyncio.Task | None = None
        self._startup_task: asyncio.Task | None = None
        self.last_mention_message: discord.Message | None = None
        self.harvest_embed_message: discord.Message | None = None
        self._lock = asyncio.Lock()

        self.bot.add_view(TimerClaimView(self, disabled=False))

    async def cog_load(self) -> None:
        self._startup_task = asyncio.create_task(self._load_and_restore_timer())

    def cog_unload(self) -> None:
        for task in (self._startup_task, self.timer_task):
            if task and not task.done():
                task.cancel()

    async def _ensure_table(self, db: aiosqlite.Connection) -> None:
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
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS timer_user_stacks (
                user_id INTEGER PRIMARY KEY,
                stack INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
            """
        )

    async def _save_settings(
        self,
        channel_id: int | None,
        mention_role_id: int | None,
        is_enabled: bool,
    ) -> None:
        async with aiosqlite.connect(DB_PATH) as db:
            await self._ensure_table(db)
            await db.execute(
                """
                INSERT INTO timer_settings (id, channel_id, mention_role_id, is_enabled, updated_at)
                VALUES (1, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    channel_id = excluded.channel_id,
                    mention_role_id = excluded.mention_role_id,
                    is_enabled = excluded.is_enabled,
                    updated_at = excluded.updated_at
                """,
                (channel_id, mention_role_id, 1 if is_enabled else 0, now_str()),
            )
            await db.commit()

    async def _save_user_stack(self, user_id: int, stack: int) -> None:
        async with aiosqlite.connect(DB_PATH) as db:
            await self._ensure_table(db)
            await db.execute(
                """
                INSERT INTO timer_user_stacks (user_id, stack, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    stack = excluded.stack,
                    updated_at = excluded.updated_at
                """,
                (user_id, stack, now_str()),
            )
            await db.commit()

    async def _clear_user_stack(self, user_id: int) -> None:
        async with aiosqlite.connect(DB_PATH) as db:
            await self._ensure_table(db)
            await db.execute(
                "DELETE FROM timer_user_stacks WHERE user_id = ?",
                (user_id,),
            )
            await db.commit()

    async def _load_and_restore_timer(self) -> None:
        try:
            await self.bot.wait_until_ready()
            async with aiosqlite.connect(DB_PATH) as db:
                await self._ensure_table(db)
                async with db.execute(
                    "SELECT channel_id, mention_role_id, is_enabled FROM timer_settings WHERE id = 1"
                ) as cur:
                    row = await cur.fetchone()

                async with db.execute(
                    "SELECT user_id, stack FROM timer_user_stacks WHERE stack > 0"
                ) as stack_cur:
                    stack_rows = await stack_cur.fetchall()

            self.user_stacks = {
                int(uid): int(st) % STACKS_PER_POINT for uid, st in stack_rows
            }

            if not row:
                return

            self.channel_id, self.mention_role_id, enabled = row
            self.is_enabled = bool(enabled)

            if self.is_enabled and self.channel_id is not None:
                next_harvest = now_kst() + timedelta(seconds=TIMER_SECONDS)
                await self._update_harvest_embed(
                    embed=build_waiting_embed(next_harvest),
                    disabled=True,
                )
                await self.start_countdown()
        except asyncio.CancelledError:
            return

    async def _ensure_admin(self, interaction: discord.Interaction) -> bool:
        if not is_admin(interaction):
            await interaction.response.send_message(
                "이 명령어는 **관리자**만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    async def _get_target_channel(self) -> discord.abc.Messageable | None:
        if self.channel_id is None:
            return None
        channel = self.bot.get_channel(self.channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(self.channel_id)
            except discord.DiscordException:
                return None
        return channel if isinstance(channel, discord.abc.Messageable) else None

    async def _clear_mention_message(self) -> None:
        if self.last_mention_message is None:
            return
        try:
            await self.last_mention_message.delete()
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass
        finally:
            self.last_mention_message = None

    async def _update_harvest_embed(
        self,
        embed: discord.Embed,
        disabled: bool,
        message: discord.Message | None = None,
    ) -> discord.Message | None:
        channel = await self._get_target_channel()
        if channel is None:
            return None

        view = TimerClaimView(self, disabled=disabled)
        target = message or self.harvest_embed_message

        if target is not None:
            try:
                await target.edit(embed=embed, view=view)
                self.harvest_embed_message = target
                return target
            except discord.NotFound:
                self.harvest_embed_message = None
            except discord.HTTPException as e:
                print(f"[TimerCog][WARN] 임베드 수정 실패, 새 메시지 전송 시도: {e}")
                self.harvest_embed_message = None

        msg = await channel.send(embed=embed, view=view)
        self.harvest_embed_message = msg
        return msg

    async def grant_timer_point(self, user_id: int, nickname: str) -> int:
        timestamp = now_str()
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                """
                INSERT INTO contribution_logs (user_id, nickname, reason, delta, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, nickname, TIMER_REASON, 1, timestamp),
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
                (user_id, nickname, 1, timestamp),
            )
            async with db.execute(
                "SELECT total_score FROM user_scores WHERE user_id = ?",
                (user_id,),
            ) as cur:
                row = await cur.fetchone()
            await db.commit()
        return row[0] if row else 1

    async def send_timer_notification(self) -> None:
        channel = await self._get_target_channel()
        if channel is None:
            return

        await self._clear_mention_message()
        if self.mention_role_id is not None:
            self.last_mention_message = await channel.send(
                content=f"<@&{self.mention_role_id}>"
            )

        await self._update_harvest_embed(
            embed=build_ready_embed(),
            disabled=False,
        )

    async def _countdown_once(self) -> None:
        try:
            await asyncio.sleep(TIMER_SECONDS)
            if self.is_enabled:
                await self.send_timer_notification()
        except asyncio.CancelledError:
            return
        except Exception as e:
            print(f"[TimerCog][ERROR] 카운트다운 실행 중 오류: {e}")
        finally:
            self.timer_task = None

    async def start_countdown(self) -> None:
        async with self._lock:
            if self.timer_task and not self.timer_task.done():
                self.timer_task.cancel()
            if self.channel_id is not None and self.is_enabled:
                self.timer_task = asyncio.create_task(self._countdown_once())

    async def stop_timer(self) -> bool:
        async with self._lock:
            was_active = self.is_enabled or (
                self.timer_task is not None and not self.timer_task.done()
            )
            if not was_active:
                return False

            self.is_enabled = False
            if self.timer_task and not self.timer_task.done():
                self.timer_task.cancel()
            self.timer_task = None

        await self._save_settings(
            channel_id=self.channel_id,
            mention_role_id=self.mention_role_id,
            is_enabled=False,
        )
        return True

    @app_commands.command(
        name="타이머설정",
        description="[관리자] 15분 벌꿀 채집 타이머 채널과 멘션 역할을 설정하고 시작합니다.",
    )
    @app_commands.default_permissions(administrator=True)
    @app_commands.describe(
        채널="15분 뒤 벌꿀 채집 알림을 보낼 텍스트 채널",
        멘션_역할="알림 시 함께 멘션할 역할 (선택)",
    )
    async def set_timer(
        self,
        interaction: discord.Interaction,
        채널: discord.TextChannel,
        멘션_역할: discord.Role | None = None,
    ) -> None:
        if not await self._ensure_admin(interaction):
            return

        if self.channel_id != 채널.id:
            self.harvest_embed_message = None

        self.channel_id = 채널.id
        self.mention_role_id = 멘션_역할.id if 멘션_역할 is not None else None
        self.is_enabled = True

        await self._save_settings(
            channel_id=self.channel_id,
            mention_role_id=self.mention_role_id,
            is_enabled=True,
        )

        next_harvest = now_kst() + timedelta(seconds=TIMER_SECONDS)
        await self._update_harvest_embed(
            embed=build_waiting_embed(next_harvest),
            disabled=True,
        )
        await self.start_countdown()

        role_text = 멘션_역할.mention if 멘션_역할 is not None else "없음"
        await interaction.response.send_message(
            f"🍯 벌꿀 채집 타이머가 설정되고 **15분 카운트다운**을 시작했습니다!\n"
            f"• 알림 채널: {채널.mention}\n"
            f"• 멘션 역할: {role_text}\n"
            f"• 개인별로 선착순 채집을 **2회** 달성할 때마다 **+1점**이 지급됩니다.",
            ephemeral=True,
        )

    @app_commands.command(
        name="타이머중지",
        description="[관리자] 현재 진행 중인 15분 벌꿀 채집 타이머를 중지합니다.",
    )
    @app_commands.default_permissions(administrator=True)
    async def stop_timer_command(self, interaction: discord.Interaction) -> None:
        if not await self._ensure_admin(interaction):
            return

        stopped = await self.stop_timer()
        if not stopped:
            await interaction.response.send_message(
                "현재 활성화 된 타이머가 없습니다",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            "⏹️ 진행 중인 15분 벌꿀 채집 타이머를 중지했습니다.",
            ephemeral=True,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(TimerCog(bot))