import asyncio
import logging

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands


logger = logging.getLogger(__name__)
GEMINI_MODEL = "gemini-3.8-flash"


class GeminiAPIError(Exception):
    def __init__(self, status):
        if status in (400, 401, 403):
            message = (
                "Gemini rejected that key or request. Check that the key is valid "
                "and has Gemini API access."
            )
        elif status == 429:
            message = "Gemini's rate limit or quota was reached. Please try again later."
        elif status == 404:
            message = (
                "Gemini could not find this model for your key. Check model availability "
                "in Google AI Studio."
            )
        else:
            message = f"Gemini returned an error (HTTP {status}). Please try again later."
        super().__init__(message)


class GeminiKeyModal(discord.ui.Modal, title="Set your Gemini API key"):
    def __init__(self, cog, channel_id):
        super().__init__(timeout=300)
        self.cog = cog
        self.channel_id = channel_id
        self.api_key = discord.ui.TextInput(
            label="Google Gemini API key",
            placeholder="Paste your key from Google AI Studio",
            min_length=1,
            max_length=512,
            required=True,
        )
        self.add_item(self.api_key)

    async def on_submit(self, interaction: discord.Interaction):
        api_key = self.api_key.value.strip()
        if not api_key:
            await interaction.response.send_message(
                "Please enter a Gemini API key.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            await self.cog._verify_gemini_key(api_key)
        except GeminiAPIError as error:
            await interaction.edit_original_response(content=f"❌ {error}")
            return
        except asyncio.TimeoutError:
            logger.warning("Gemini key verification timed out")
            await interaction.edit_original_response(
                content="Gemini took too long to verify that key. Please try again."
            )
            return
        except (aiohttp.ClientError, ValueError):
            logger.exception("Gemini key verification request failed")
            await interaction.edit_original_response(
                content="I couldn't reach Gemini to verify that key. Please try again later."
            )
            return

        channel = interaction.channel
        self.cog.chat_users[interaction.user.id] = {
            "api_key": api_key,
            "channel_id": self.channel_id,
            "history": [],
        }
        await interaction.edit_original_response(
            content="✅ Gemini API key verified. Chat is enabled in this channel."
        )
        if channel is not None:
            await channel.send(
                "✅ Gemini chat is enabled in this channel. Messages you send here are "
                "sent to Google Gemini. Use `/cielchat enable:False` to disable chat and "
                "clear your saved key."
            )


class FunCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.chat_users = {}
        self.user_locks = {}

    async def _verify_gemini_key(self, api_key):
        if self.bot.session is None:
            raise GeminiAPIError(503)

        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{GEMINI_MODEL}"
        )
        async with self.bot.session.get(
            url,
            headers={"x-goog-api-key": api_key},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as response:
            if response.status >= 400:
                raise GeminiAPIError(response.status)
            model = await response.json()
            if "generateContent" not in model.get("supportedGenerationMethods", []):
                raise GeminiAPIError(501)

    async def _generate_content(
        self, api_key, contents, system_instruction, max_output_tokens
    ):
        if self.bot.session is None:
            raise GeminiAPIError(503)

        request_body = {
            "systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": contents,
            "generationConfig": {"maxOutputTokens": max_output_tokens},
        }
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{GEMINI_MODEL}:generateContent"
        )
        async with self.bot.session.post(
            url,
            json=request_body,
            headers={"x-goog-api-key": api_key},
            timeout=aiohttp.ClientTimeout(total=45),
        ) as response:
            if response.status >= 400:
                raise GeminiAPIError(response.status)
            return await response.json()

    @app_commands.command(name="cielchat", description="💬 Toggle personal chat mode with Ciel")
    @app_commands.describe(enable="Turn chat mode on or off")
    async def ciel_chat(self, interaction: discord.Interaction, enable: bool):
        """Enable Gemini chat or clear its saved key and chat history."""
        if enable:
            if interaction.user.id in self.chat_users:
                await interaction.response.send_message(
                    "Gemini chat is already enabled. Use `/cielchat enable:False` "
                    "to clear your key before setting a different one.",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_modal(
                    GeminiKeyModal(self, interaction.channel_id)
                )
        else:
            if self.chat_users.pop(interaction.user.id, None):
                lock = self.user_locks.get(interaction.user.id)
                if lock is not None and not lock.locked():
                    self.user_locks.pop(interaction.user.id, None)
                await interaction.response.send_message(
                    "🔇 Gemini chat disabled. Your saved key and chat history were cleared.",
                    ephemeral=True,
                )
            else:
                await interaction.response.send_message(
                    "Gemini chat isn't enabled. Use `/cielchat enable:True` to set it up.",
                    ephemeral=True,
                )

    @commands.Cog.listener("on_message")
    async def handle_ciel_chat(self, message: discord.Message):
        """Send enabled users' messages to Gemini and reply with the result."""
        user_id = message.author.id
        user_data = self.chat_users.get(user_id)
        if (
            message.author.bot
            or user_data is None
            or message.channel.id != user_data["channel_id"]
        ):
            return

        if not message.content.strip():
            await message.reply(
                "I received your message but couldn't read its text. If you sent text, "
                "enable **Message Content Intent** for this bot in the Discord Developer "
                "Portal, then restart the bot.",
                mention_author=False,
            )
            return

        context = await self.bot.get_context(message)
        if context.valid:
            return

        lock = self.user_locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            user_data = self.chat_users.get(user_id)
            if user_data is None:
                return

            history = user_data["history"]
            contents = [
                *history[-10:],
                {"role": "user", "parts": [{"text": message.content.strip()}]},
            ]
            try:
                result = await self._generate_content(
                    user_data["api_key"],
                    contents,
                    (
                        "You are Ciel, the friendly assistant for this Discord bot. "
                        "Be helpful, kind, and concise."
                    ),
                    max_output_tokens=512,
                )
                if self.chat_users.get(user_id) is not user_data:
                    return
            except GeminiAPIError as error:
                if self.chat_users.get(user_id) is not user_data:
                    return
                await message.reply(str(error), mention_author=False)
                return
            except asyncio.TimeoutError:
                if self.chat_users.get(user_id) is not user_data:
                    return
                logger.warning("Gemini request timed out for user %s", user_id)
                await message.reply("Gemini took too long to respond. Please try again.", mention_author=False)
                return
            except (aiohttp.ClientError, ValueError):
                if self.chat_users.get(user_id) is not user_data:
                    return
                logger.exception("Gemini request failed for user %s", user_id)
                await message.reply("I couldn't reach Gemini. Please try again later.", mention_author=False)
                return

            if self.chat_users.get(user_id) is not user_data:
                return

            candidates = result.get("candidates", [])
            parts = candidates[0].get("content", {}).get("parts", []) if candidates else []
            reply = "\n".join(
                part["text"]
                for part in parts
                if not part.get("thought", False)
                and isinstance(part.get("text"), str)
            ).strip()
            if not reply:
                block_reason = result.get("promptFeedback", {}).get("blockReason")
                if block_reason:
                    await message.reply(
                        "Gemini couldn't respond to that message because it was blocked by its safety filters.",
                        mention_author=False,
                    )
                else:
                    await message.reply(
                        "Gemini returned an empty response. Please try rephrasing your message.",
                        mention_author=False,
                    )
                return

            history.extend([
                {"role": "user", "parts": [{"text": message.content.strip()}]},
                {"role": "model", "parts": [{"text": reply}]},
            ])
            del history[:-10]

            for offset in range(0, len(reply), 1900):
                if self.chat_users.get(user_id) is not user_data:
                    return
                chunk = reply[offset:offset + 1900]
                if offset == 0:
                    await message.reply(
                        chunk,
                        mention_author=False,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                else:
                    await message.channel.send(
                        chunk,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )

async def setup(bot):
    await bot.add_cog(FunCog(bot))
