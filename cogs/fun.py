import asyncio

import discord
from discord import app_commands
from discord.ext import commands


class FunCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="cielchat", description="💬 Toggle personal chat mode with Ciel")
    @app_commands.describe(enable="Turn chat mode on or off")
    async def ciel_chat(self, interaction: discord.Interaction, enable: bool):
        """Toggle personal chat mode with Ciel"""
        if not hasattr(self.bot, 'ciel_chat_users'):
            self.bot.ciel_chat_users = {}

        if enable:
            # Ask for API key if not already provided
            if interaction.user.id not in self.bot.ciel_chat_users:
                await interaction.response.send_message(
                    "🔑 Please provide your Anthropic API key to enable Ciel chat mode:",
                    ephemeral=True
                )

                def check(m):
                    return m.author.id == interaction.user.id and m.channel.id == interaction.channel_id

                try:
                    msg = await self.bot.wait_for('message', timeout=60.0, check=check)
                    api_key = msg.content.strip()

                    # Validate API key format (basic check)
                    if not api_key.startswith('sk-ant-') or len(api_key) < 32:
                        await interaction.followup.send(
                            "❌ Invalid API key format. Please provide a valid Anthropic API key.",
                            ephemeral=True
                        )
                        return

                    # Store the API key (in a real implementation, you would encrypt this)
                    self.bot.ciel_chat_users[interaction.user.id] = {
                        "api_key": api_key,
                        "enabled": True
                    }

                    await interaction.followup.send(
                        "✅ Ciel chat mode enabled! You can now chat with Ciel personally.\n" +
                        "Type your messages normally, and Ciel will respond with her personality.\n" +
                        "To disable, use `/cielchat enable:False`.",
                        ephemeral=False
                    )
                except asyncio.TimeoutError:
                    await interaction.followup.send(
                        "⏰ API key entry timed out. Please try again with `/cielchat enable:True`.",
                        ephemeral=True
                    )
            else:
                # Enable existing chat mode
                self.bot.ciel_chat_users[interaction.user.id]["enabled"] = True
                await interaction.response.send_message(
                    "✅ Ciel chat mode re-enabled! You can continue chatting with Ciel.",
                    ephemeral=False
                )
        else:
            # Disable chat mode
            if interaction.user.id in self.bot.ciel_chat_users:
                self.bot.ciel_chat_users[interaction.user.id]["enabled"] = False
                await interaction.response.send_message(
                    "🔇 Ciel chat mode disabled. You won't receive personal responses from Ciel anymore.",
                    ephemeral=False
                )
            else:
                await interaction.response.send_message(
                    "❌ You don't have Ciel chat mode enabled. Use `/cielchat enable:True` to enable it.",
                    ephemeral=True
                )

    @commands.Cog.listener()
    async def handle_ciel_chat(self, message: discord.Message):
        """Handle messages when Ciel chat mode is enabled"""
        if not hasattr(self.bot, 'ciel_chat_users') or message.author.id not in self.bot.ciel_chat_users:
            return

        user_data = self.bot.ciel_chat_users[message.author.id]
        if not user_data.get("enabled"):
            return

        # Skip if the message is from the bot itself
        if message.author == self.bot.user:
            return

        # Skip if the message is a command
        context = await self.bot.get_context(message)
        if context.valid:
            return

        # Process the message with Ciel's personality
        try:
            # In a real implementation, you would use the Anthropic API here
            # with the stored API key and Ciel's personality prompt
            response = (
                f"💬 Ciel's response to '{message.content}':\n"
                "As Ciel, I would say... (this is a placeholder response)\n"
                "Remember, I'm Ciel from Tsukihime and Fate/Grand Order! I'm cheerful, kind, and always ready to help.\n"
                "How can I assist you today?"
            )

            await message.channel.send(response)
        except Exception as e:
            await message.channel.send(f"❌ Error processing Ciel chat: {str(e)}")

async def setup(bot):
    await bot.add_cog(FunCog(bot))
