from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import aiosqlite
import discord
import pytest

from cogs.player_search import PlayerSearchFeedbackView
from db.schema import apply_migrations


@pytest.mark.asyncio
async def test_player_search_feedback_view_interaction_check():
    view = PlayerSearchFeedbackView(author_id=123)

    # Matching author
    interaction = MagicMock(spec=discord.Interaction)
    interaction.user.id = 123
    interaction.response.send_message = AsyncMock()

    result = await view.interaction_check(interaction)
    assert result is True
    interaction.response.send_message.assert_not_called()

    # Different author
    interaction = MagicMock(spec=discord.Interaction)
    interaction.user.id = 456
    interaction.response.send_message = AsyncMock()

    result = await view.interaction_check(interaction)
    assert result is False
    interaction.response.send_message.assert_called_once_with(
        "只有發起查詢的玩家可以回報。", ephemeral=True
    )


@pytest.mark.asyncio
async def test_player_search_feedback_view_handle_feedback():
    view = PlayerSearchFeedbackView(author_id=123)

    interaction = MagicMock(spec=discord.Interaction)
    interaction.user.id = 123
    interaction.response.edit_message = AsyncMock()
    interaction.followup.send = AsyncMock()

    await view._handle_feedback(interaction, "正確")

    for child in view.children:
        assert child.disabled is True

    interaction.response.edit_message.assert_called_once_with(view=view)
    interaction.followup.send.assert_called_once_with(
        "感謝您的回報！已記錄此結果。", ephemeral=True
    )


@pytest.mark.asyncio
async def test_player_search_feedback_view_persists_to_db(tmp_path):
    db = await aiosqlite.connect(str(tmp_path / "feedback.db"))
    try:
        await apply_migrations(db)
        bot = SimpleNamespace(db=db, db_write_lock=None)
        view = PlayerSearchFeedbackView(
            author_id=123,
            bot=bot,
            target_name="驕傲o",
            server_name="萊涅01",
            result_kind="high",
        )

        interaction = MagicMock(spec=discord.Interaction)
        interaction.user.id = 123
        interaction.response.edit_message = AsyncMock()
        interaction.followup.send = AsyncMock()

        await view._handle_feedback(interaction, "正確")

        async with db.execute(
            """
            SELECT user_id, target_name, server_name, result_kind, verdict
            FROM search_feedback
            """
        ) as cur:
            row = await cur.fetchone()
        assert row == (123, "驕傲o", "萊涅01", "high", "正確")
    finally:
        await db.close()
