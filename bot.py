import discord
from discord.ext import commands, tasks
from discord import app_commands
import json
from datetime import datetime, timedelta
import os

# ================= CONFIG =================
SUPPORT_ROLE = "Support"
LOG_CHANNEL = "ticket-logs"
TICKET_CATEGORY = "TICKETS"
AUTO_CLOSE_HOURS = 24

VOUCH_FILE = "vouches.json"
LANG_FILE = "language.json"

# ================= INTENTS =================
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)

# ================= FILE HELPERS =================
def load_json(file, default):
    if not os.path.exists(file):
        with open(file, "w") as f:
            json.dump(default, f)
        return default
    with open(file, "r") as f:
        return json.load(f)

def save_json(file, data):
    with open(file, "w") as f:
        json.dump(data, f, indent=4)

# ================= DATABASES =================
vouches = load_json(VOUCH_FILE, {})
server_language = load_json(LANG_FILE, {})
ticket_activity = {}

# ================= LANGUAGES =================
LANG = {
    "en": {
        "panel_title": "🎟 Ticket System",
        "panel_desc": "Select a ticket type below",
        "support": "🎟 Support Ticket",
        "purchase": "🛒 Purchase Ticket",
        "support_msg": "🎟 **Support Ticket**\nWelcome {user}\nStaff will assist you shortly.",
        "purchase_msg": "🛒 **Purchase Ticket**\nWelcome {user}\nPlease explain your order.",
        "ticket_created": "✅ Ticket created:",
        "renamed": "✅ Ticket renamed",
        "not_ticket": "❌ This is not a ticket channel",
        "close": "❌ Close Ticket",
        "vouch_self": "❌ You cannot vouch for yourself",
        "vouch_added": "⭐ {user} now has **{count}** vouches",
        "language_set": "🌍 Language set to"
    }
}

def lang(guild_id):
    return server_language.get(str(guild_id), "en")

def t(guild_id, key, **kwargs):
    return LANG[lang(guild_id)][key].format(**kwargs)

# ================= EVENTS =================
@bot.event
async def on_ready():
    await bot.tree.sync()
    auto_close.start()
    print(f"✅ Online as {bot.user}")

@bot.event
async def on_message(message):
    if message.guild and message.channel.name.startswith("ticket-"):
        ticket_activity[message.channel.id] = datetime.utcnow()
    await bot.process_commands(message)

# ================= VIEWS =================
class TicketPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="🎟 Support Ticket", style=discord.ButtonStyle.green)
    async def support(self, interaction: discord.Interaction, _):
        await create_ticket(interaction, "support")

    @discord.ui.button(label="🛒 Purchase Ticket", style=discord.ButtonStyle.blurple)
    async def purchase(self, interaction: discord.Interaction, _):
        await create_ticket(interaction, "purchase")

class CloseTicket(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="❌ Close Ticket", style=discord.ButtonStyle.red)
    async def close(self, interaction: discord.Interaction, _):
        await close_ticket(interaction.channel, interaction.user)

# ================= CORE FUNCTIONS =================
async def create_ticket(interaction, ttype):
    guild = interaction.guild
    category = discord.utils.get(guild.categories, name=TICKET_CATEGORY)
    if not category:
        category = await guild.create_category(TICKET_CATEGORY)

    support = discord.utils.get(guild.roles, name=SUPPORT_ROLE)

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        interaction.user: discord.PermissionOverwrite(view_channel=True),
        guild.me: discord.PermissionOverwrite(view_channel=True)
    }
    if support:
        overwrites[support] = discord.PermissionOverwrite(view_channel=True)

    channel = await guild.create_text_channel(
        f"ticket-{interaction.user.name}",
        category=category,
        overwrites=overwrites
    )

    ticket_activity[channel.id] = datetime.utcnow()

    msg_key = "support_msg" if ttype == "support" else "purchase_msg"
    await channel.send(
        t(guild.id, msg_key, user=interaction.user.mention),
        view=CloseTicket()
    )

    await interaction.response.send_message(
        f"{t(guild.id,'ticket_created')} {channel.mention}",
        ephemeral=True
    )

async def close_ticket(channel, closed_by):
    log = discord.utils.get(channel.guild.text_channels, name=LOG_CHANNEL)
    transcript = ""

    async for msg in channel.history(limit=300, oldest_first=True):
        transcript += f"[{msg.created_at}] {msg.author}: {msg.content}\n"

    if log:
        await log.send(
            f"🧾 **{channel.name}** closed by {closed_by.mention}\n```{transcript[:1900]}```"
        )

    await channel.delete()

# ================= COMMANDS =================
@bot.tree.command(name="panel", description="Send the ticket panel")
async def panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title=t(interaction.guild.id, "panel_title"),
        description=t(interaction.guild.id, "panel_desc"),
        color=discord.Color.blue()
    )
    await interaction.channel.send(embed=embed, view=TicketPanel())
    await interaction.response.send_message("✅ Panel sent", ephemeral=True)

@bot.tree.command(name="rename", description="Rename a ticket")
async def rename(interaction: discord.Interaction, name: str):
    if not interaction.channel.name.startswith("ticket-"):
        return await interaction.response.send_message(
            t(interaction.guild.id, "not_ticket"), ephemeral=True
        )
    await interaction.channel.edit(name=name)
    await interaction.response.send_message(t(interaction.guild.id, "renamed"))

@bot.tree.command(name="vouch", description="Vouch for a user")
async def vouch(interaction: discord.Interaction, user: discord.Member):
    if user.id == interaction.user.id:
        return await interaction.response.send_message(
            t(interaction.guild.id, "vouch_self"), ephemeral=True
        )

    uid = str(user.id)
    vouches[uid] = vouches.get(uid, 0) + 1
    save_json(VOUCH_FILE, vouches)

    await interaction.response.send_message(
        t(interaction.guild.id, "vouch_added", user=user.mention, count=vouches[uid])
    )

@bot.tree.command(name="language", description="Set bot language (admin)")
async def language(interaction: discord.Interaction, lang_code: str):
    if not interaction.user.guild_permissions.administrator:
        return await interaction.response.send_message("❌ Admin only", ephemeral=True)

    if lang_code not in LANG:
        return await interaction.response.send_message("❌ Unsupported language", ephemeral=True)

    server_language[str(interaction.guild.id)] = lang_code
    save_json(LANG_FILE, server_language)

    await interaction.response.send_message(
        f"{t(interaction.guild.id,'language_set')} **{lang_code.upper()}**"
    )

# ================= AUTO CLOSE =================
@tasks.loop(minutes=30)
async def auto_close():
    now = datetime.utcnow()
    for cid, last in list(ticket_activity.items()):
        if now - last > timedelta(hours=AUTO_CLOSE_HOURS):
            channel = bot.get_channel(cid)
            if channel:
                await close_ticket(channel, bot.user)
            ticket_activity.pop(cid, None)

# ================= RUN =================
import os
bot.run(os.getenv("TOKEN"))
