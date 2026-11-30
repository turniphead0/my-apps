"""Linkten (YouTube, SoundCloud, Spotify değil) müzik çalan Discord botu.

Ses bilgisayarından değil, botun çalıştığı makinenin internetinden alınır; yani bot
bir sunucuda/VPS'te 7/24 çalışabilir. Windows, Linux ve Docker'da çalışır.

Komutlar: /oynat, /atla, /sira, /simdi, /duraklat, /devam, /ses, /karistir,
/temizle, /cikar, /dongu, /durdur

Çalıştırma:
    python muzik_botu.py
    python muzik_botu.py --test "link veya arama"   -> Discord'a bağlanmadan linki çözmeyi dener
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import random
import re
import shutil
import sys
import time
from collections import deque
from dataclasses import dataclass, field

import discord
import yt_dlp
from discord import app_commands
from dotenv import load_dotenv

log = logging.getLogger("muzik-botu")

KLASOR = os.path.dirname(os.path.abspath(__file__))
ENV_DOSYASI = os.path.join(KLASOR, ".env")
load_dotenv(ENV_DOSYASI)


def _ortam(ad: str, varsayilan: str = "") -> str:
    return os.getenv(ad, varsayilan).strip()


TOKEN = _ortam("DISCORD_TOKEN")
GUILD_ID = _ortam("GUILD_ID")
IZINLI_IDLER = {int(x) for x in _ortam("ALLOWED_USER_IDS").replace(" ", "").split(",") if x}
IZINLI_ROL = _ortam("ALLOWED_ROLE")  # ör. "DJ"; boşsa herkes kullanabilir
VARSAYILAN_SES = int(_ortam("DEFAULT_VOLUME", "60") or 60)
MAKS_LISTE = int(_ortam("MAX_PLAYLIST", "100") or 100)
BOSTA_CIKIS_SN = int(_ortam("IDLE_TIMEOUT", "300") or 300)
COOKIES = _ortam("YTDLP_COOKIES")  # YouTube "bot musun" derse: cookies.txt yolu
PROXY = _ortam("YTDLP_PROXY")


# ---------------------------------------------------------------- araçlar


def _bin_klasorlerini_ekle():
    """Taşınabilir pakette ffmpeg/deno 'bin' klasöründe durur; PATH'e ekle."""
    ekler = [os.path.join(KLASOR, "bin"), os.path.join(os.path.dirname(sys.executable), "Scripts")]
    os.environ["PATH"] = os.pathsep.join([*ekler, os.environ.get("PATH", "")])


_bin_klasorlerini_ekle()


def ffmpeg_yolu() -> str:
    yol = shutil.which("ffmpeg")
    if yol:
        return yol
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise SystemExit("FFmpeg bulunamadı. 'pip install imageio-ffmpeg' ya da sisteme ffmpeg kur.")


def deno_yolu() -> str | None:
    """yt-dlp YouTube için bir JavaScript motoru (deno) ister."""
    yol = shutil.which("deno")
    if yol:
        return yol
    try:
        import deno

        return deno.find_deno_bin()
    except Exception:
        return None


FFMPEG = ffmpeg_yolu()
DENO = deno_yolu()


def sure_yaz(sn: float | int | None) -> str:
    if not sn:
        return "canlı" if sn == 0 else "?"
    sn = int(sn)
    s, kalan = divmod(sn, 3600)
    d, sn = divmod(kalan, 60)
    return f"{s}:{d:02}:{sn:02}" if s else f"{d}:{sn:02}"


# ---------------------------------------------------------------- yt-dlp


def _ytdl_ayarlari(duz_liste: bool) -> dict:
    ayar = {
        "format": "bestaudio[acodec=opus]/bestaudio/best",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": False,
        "playlistend": MAKS_LISTE,
        "default_search": "ytsearch",
        "source_address": "0.0.0.0",  # IPv6 sorunlarını önler
        "extract_flat": "in_playlist" if duz_liste else False,
        "skip_download": True,
    }
    if DENO:
        ayar["js_runtimes"] = {"deno": {"path": DENO}}
    if COOKIES:
        ayar["cookiefile"] = COOKIES if os.path.isabs(COOKIES) else os.path.join(KLASOR, COOKIES)
    if PROXY:
        ayar["proxy"] = PROXY
    return ayar


@dataclass
class Parca:
    baslik: str
    sayfa: str  # sonradan yeniden çözülebilen link
    sure: int | None = None
    isteyen: str = ""
    kucuk_resim: str | None = None
    akis: str | None = None  # gerçek ses adresi (birkaç saatte geçersiz olur)
    basliklar: dict = field(default_factory=dict)
    cozuldu: float = 0.0

    @property
    def etiket(self) -> str:
        return f"[{self.baslik}]({self.sayfa}) `{sure_yaz(self.sure)}`"


def _girdiyi_hazirla(sorgu: str) -> str:
    sorgu = sorgu.strip().strip("<>")
    if re.match(r"^https?://", sorgu):
        return sorgu
    return f"ytsearch1:{sorgu}"


def _bilgiden_parca(bilgi: dict, isteyen: str) -> Parca:
    sayfa = bilgi.get("webpage_url") or bilgi.get("original_url") or bilgi.get("url") or ""
    if sayfa and not sayfa.startswith("http") and bilgi.get("ie_key") == "Youtube":
        sayfa = f"https://www.youtube.com/watch?v={sayfa}"
    return Parca(
        baslik=bilgi.get("title") or "Bilinmeyen",
        sayfa=sayfa,
        sure=int(bilgi["duration"]) if bilgi.get("duration") else (0 if bilgi.get("is_live") else None),
        isteyen=isteyen,
        kucuk_resim=bilgi.get("thumbnail") or ((bilgi.get("thumbnails") or [{}])[-1].get("url")),
    )


def linki_coz(sorgu: str, isteyen: str = "") -> tuple[list[Parca], str | None]:
    """Linki/aramayı parça listesine çevirir. (parcalar, oynatma_listesi_adi)"""
    with yt_dlp.YoutubeDL(_ytdl_ayarlari(duz_liste=True)) as ydl:
        bilgi = ydl.extract_info(_girdiyi_hazirla(sorgu), download=False)
    if bilgi is None:
        return [], None
    if "entries" in bilgi:
        girdiler = [g for g in bilgi["entries"] if g][:MAKS_LISTE]
        parcalar = [_bilgiden_parca(g, isteyen) for g in girdiler]
        # Arama sonucu ise (ytsearch1) liste adı gösterme
        ad = None if bilgi.get("extractor_key", "").endswith("Search") else bilgi.get("title")
        return parcalar, ad
    p = _bilgiden_parca(bilgi, isteyen)
    _akisi_doldur(p, bilgi)
    return [p], None


def _akisi_doldur(p: Parca, bilgi: dict):
    p.akis = bilgi.get("url")
    p.basliklar = bilgi.get("http_headers") or {}
    p.cozuldu = time.time()
    p.baslik = bilgi.get("title") or p.baslik
    if bilgi.get("duration"):
        p.sure = int(bilgi["duration"])
    p.kucuk_resim = bilgi.get("thumbnail") or p.kucuk_resim


def akisi_coz(p: Parca):
    """Çalmadan hemen önce gerçek ses adresini al (adresler birkaç saatte eskir)."""
    if p.akis and time.time() - p.cozuldu < 20 * 60:
        return
    with yt_dlp.YoutubeDL(_ytdl_ayarlari(duz_liste=False)) as ydl:
        bilgi = ydl.extract_info(p.sayfa, download=False)
    if bilgi and "entries" in bilgi:
        bilgi = next((g for g in bilgi["entries"] if g), None)
    if not bilgi or not bilgi.get("url"):
        raise RuntimeError("ses adresi alınamadı")
    _akisi_doldur(p, bilgi)


def ffmpeg_kaynagi(p: Parca) -> discord.AudioSource:
    basliklar = "".join(f"{k}: {v}\r\n" for k, v in p.basliklar.items())
    once = "-reconnect 1 -reconnect_streamed 1 -reconnect_on_network_error 1 -reconnect_delay_max 5 -nostdin"
    if basliklar:
        once += f' -headers "{basliklar}"'
    return discord.FFmpegPCMAudio(
        p.akis, executable=FFMPEG, before_options=once, options="-vn -loglevel error"
    )


# ---------------------------------------------------------------- sunucu başına çalar


class Calar:
    def __init__(self, bot: "MuzikBotu", guild: discord.Guild):
        self.bot = bot
        self.guild = guild
        self.sira: deque[Parca] = deque()
        self.simdiki: Parca | None = None
        self.ses = VARSAYILAN_SES / 100
        self.dongu = "kapalı"  # kapalı / parça / sıra
        self.metin_kanali: discord.abc.Messageable | None = None
        self._siradaki = asyncio.Event()
        self._gorev = asyncio.create_task(self._dongu())
        self._atla_istendi = False

    @property
    def vc(self) -> discord.VoiceClient | None:
        return self.guild.voice_client  # type: ignore[return-value]

    def ekle(self, parcalar: list[Parca]):
        self.sira.extend(parcalar)
        self._siradaki.set()

    async def _duyur(self, metin: str | None = None, embed: discord.Embed | None = None):
        if self.metin_kanali is None:
            return
        try:
            await self.metin_kanali.send(content=metin, embed=embed)
        except discord.HTTPException:
            pass

    async def _dongu(self):
        while True:
            self._siradaki.clear()
            if not self.sira:
                try:
                    await asyncio.wait_for(self._siradaki.wait(), timeout=BOSTA_CIKIS_SN)
                except asyncio.TimeoutError:
                    if self.vc and not self.vc.is_playing():
                        await self._duyur("💤 Bir süredir çalan bir şey yok, kanaldan çıkıyorum.")
                        await self.kapat()
                        return
                    continue
                continue
            p = self.sira.popleft()
            vc = self.vc
            if vc is None or not vc.is_connected():
                self.sira.appendleft(p)
                await asyncio.sleep(1)
                continue
            try:
                await asyncio.to_thread(akisi_coz, p)
            except Exception as e:
                log.warning("%s çözülemedi: %s", p.sayfa, e)
                await self._duyur(f"⚠️ **{p.baslik}** çalınamadı, atlıyorum. (`{str(e)[:150]}`)")
                continue
            self.simdiki = p
            bitti = asyncio.Event()
            dongu = self.bot.loop

            def sonra(hata, _b=bitti):
                if hata:
                    log.error("Çalma hatası: %s", hata)
                dongu.call_soon_threadsafe(_b.set)

            kaynak = discord.PCMVolumeTransformer(ffmpeg_kaynagi(p), volume=self.ses)
            try:
                vc.play(kaynak, after=sonra)
            except discord.ClientException as e:
                log.warning("Çalınamadı: %s", e)
                continue
            log.info("[%s] Çalıyor: %s", self.guild.name, p.baslik)
            await self._duyur(embed=self.simdi_embed(baslik="▶️ Çalıyor"))
            await bitti.wait()
            self.simdiki = None
            atlandi, self._atla_istendi = self._atla_istendi, False
            if not atlandi:
                if self.dongu == "parça":
                    self.sira.appendleft(p)
                elif self.dongu == "sıra":
                    self.sira.append(p)
            if not self.sira and self.vc:
                await self._duyur("✅ Sıra bitti. `/oynat` ile yeni bir şey ekleyebilirsin.")

    def atla(self):
        vc = self.vc
        if vc and (vc.is_playing() or vc.is_paused()):
            self._atla_istendi = True
            vc.stop()

    def simdi_embed(self, baslik: str = "🎵 Şimdi çalıyor") -> discord.Embed:
        p = self.simdiki
        e = discord.Embed(title=baslik, color=0x5865F2)
        if p is None:
            e.description = "Şu an bir şey çalmıyor."
            return e
        e.description = p.etiket
        if p.isteyen:
            e.set_footer(text=f"İsteyen: {p.isteyen} · Sırada {len(self.sira)} parça · Ses %{int(self.ses * 100)}")
        if p.kucuk_resim:
            e.set_thumbnail(url=p.kucuk_resim)
        return e

    async def kapat(self):
        self.sira.clear()
        self.simdiki = None
        vc = self.vc
        if vc:
            vc.stop()
            await vc.disconnect(force=False)
        self.bot.calarlar.pop(self.guild.id, None)
        if asyncio.current_task() is not self._gorev:
            self._gorev.cancel()


# ---------------------------------------------------------------- bot


class MuzikBotu(discord.Client):
    def __init__(self):
        intents = discord.Intents.default()
        intents.voice_states = True
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.calarlar: dict[int, Calar] = {}
        self.davet_linki = ""

    def calar(self, guild: discord.Guild) -> Calar:
        if guild.id not in self.calarlar:
            self.calarlar[guild.id] = Calar(self, guild)
        return self.calarlar[guild.id]

    async def setup_hook(self):
        uyg = await self.application_info()
        self.davet_linki = (
            f"https://discord.com/oauth2/authorize?client_id={uyg.id}"
            "&scope=bot+applications.commands&permissions=3164160"
        )
        yuklendi = False
        if GUILD_ID:
            g = discord.Object(id=int(GUILD_ID))
            self.tree.copy_global_to(guild=g)
            try:
                await self.tree.sync(guild=g)
                yuklendi = True
                log.info("Komutlar %s sunucusuna yüklendi.", GUILD_ID)
            except discord.Forbidden:
                log.warning("%s sunucusuna erişim yok, komutlar genel yükleniyor. Davet: %s", GUILD_ID, self.davet_linki)
                self.tree.clear_commands(guild=g)
        if not yuklendi:
            await self.tree.sync()
            log.info("Komutlar tüm sunuculara yüklendi (görünmesi birkaç dakika sürebilir).")

    async def on_ready(self):
        log.info("Giriş yapıldı: %s (id %s)", self.user, self.user.id)
        log.info("FFmpeg: %s | JS motoru (deno): %s", FFMPEG, DENO or "YOK (YouTube çalışmayabilir)")
        if not self.guilds:
            log.warning("Bot hiçbir sunucuda değil. Şu linkle ekle: %s", self.davet_linki)
        await self.change_presence(activity=discord.Activity(type=discord.ActivityType.listening, name="/oynat"))


bot = MuzikBotu()


def yetkili_mi(etk: discord.Interaction) -> bool:
    if IZINLI_IDLER and etk.user.id in IZINLI_IDLER:
        return True
    if IZINLI_ROL and isinstance(etk.user, discord.Member):
        return any(r.name == IZINLI_ROL or str(r.id) == IZINLI_ROL for r in etk.user.roles)
    return not IZINLI_IDLER and not IZINLI_ROL


@bot.tree.error
async def hata_yakala(etk: discord.Interaction, hata: app_commands.AppCommandError):
    if isinstance(hata, app_commands.CheckFailure):
        mesaj = "Bu botu kullanma iznin yok."
    else:
        log.exception("Komut hatası", exc_info=hata)
        mesaj = f"Bir hata oldu: `{getattr(hata, 'original', hata)}`"
    if etk.response.is_done():
        await etk.followup.send(mesaj, ephemeral=True)
    else:
        await etk.response.send_message(mesaj, ephemeral=True)


async def _ses_kanalini_kontrol(etk: discord.Interaction, baglan: bool = False) -> Calar | None:
    """Kullanıcı bir ses kanalında mı, bot başka kanalda mı? Gerekirse bağlan."""
    if etk.guild is None or not isinstance(etk.user, discord.Member):
        await etk.response.send_message("Bu komut sunucuda kullanılmalı.", ephemeral=True)
        return None
    kanal = etk.user.voice.channel if etk.user.voice else None
    vc = etk.guild.voice_client
    if kanal is None:
        await etk.response.send_message("Önce bir ses kanalına gir.", ephemeral=True)
        return None
    if vc and vc.channel != kanal:
        bos = not [u for u in vc.channel.voice_states if u != bot.user.id]
        if not bos and vc.is_playing():
            await etk.response.send_message(f"Şu an **{vc.channel.name}** kanalında çalıyorum.", ephemeral=True)
            return None
        if baglan:
            await vc.move_to(kanal)
    elif vc is None:
        if not baglan:
            await etk.response.send_message("Şu an bir ses kanalında değilim.", ephemeral=True)
            return None
        await kanal.connect(self_deaf=True)
    c = bot.calar(etk.guild)
    c.metin_kanali = etk.channel
    return c


@bot.tree.command(name="oynat", description="Link (YouTube, SoundCloud...) ya da şarkı adı yaz, ses kanalında çalsın")
@app_commands.describe(link_veya_arama="YouTube/SoundCloud linki, oynatma listesi ya da aranacak şarkı adı")
@app_commands.check(yetkili_mi)
async def oynat(etk: discord.Interaction, link_veya_arama: str):
    if etk.guild is None or not isinstance(etk.user, discord.Member) or not etk.user.voice:
        await etk.response.send_message("Önce bir ses kanalına gir.", ephemeral=True)
        return
    await etk.response.defer(thinking=True)
    try:
        parcalar, liste_adi = await asyncio.to_thread(linki_coz, link_veya_arama, etk.user.display_name)
    except yt_dlp.utils.DownloadError as e:
        mesaj = str(e).replace("ERROR: ", "")
        ipucu = ""
        if "Sign in to confirm" in mesaj or "bot" in mesaj.lower():
            ipucu = "\nYouTube bu sunucunun IP'sini engelliyor. README'deki **cookies** adımına bak."
        await etk.followup.send(f"❌ Açılamadı: `{mesaj[:300]}`{ipucu}")
        return
    if not parcalar:
        await etk.followup.send("❌ Bir şey bulunamadı.")
        return
    # Bağlantı (defer'dan sonra olduğu için kontrolü burada elle yapıyoruz)
    kanal = etk.user.voice.channel if etk.user.voice else None
    if kanal is None:
        await etk.followup.send("Ses kanalından çıkmışsın.")
        return
    vc = etk.guild.voice_client
    if vc is None:
        await kanal.connect(self_deaf=True)
    elif vc.channel != kanal:
        dolu = [u for u in vc.channel.voice_states if u != bot.user.id]
        if dolu and vc.is_playing():
            await etk.followup.send(f"Şu an **{vc.channel.name}** kanalında çalıyorum, oraya gel.")
            return
        await vc.move_to(kanal)
    c = bot.calar(etk.guild)
    c.metin_kanali = etk.channel
    bos_muydu = c.simdiki is None and not c.sira
    c.ekle(parcalar)
    if liste_adi or len(parcalar) > 1:
        await etk.followup.send(f"📃 **{liste_adi or 'Oynatma listesi'}**: {len(parcalar)} parça sıraya eklendi.")
    elif bos_muydu:
        await etk.followup.send(f"🔎 {parcalar[0].etiket} hazırlanıyor...")
    else:
        await etk.followup.send(f"➕ Sıraya eklendi ({len(c.sira)}. sırada): {parcalar[0].etiket}")


@bot.tree.command(name="atla", description="Çalan parçayı geçer")
@app_commands.check(yetkili_mi)
async def atla(etk: discord.Interaction):
    c = await _ses_kanalini_kontrol(etk)
    if not c:
        return
    if not c.simdiki:
        await etk.response.send_message("Şu an bir şey çalmıyor.", ephemeral=True)
        return
    ad = c.simdiki.baslik
    c.atla()
    await etk.response.send_message(f"⏭️ **{ad}** geçildi.")


@bot.tree.command(name="sira", description="Sıradaki parçaları gösterir")
async def sira(etk: discord.Interaction):
    c = bot.calarlar.get(etk.guild_id or 0)
    if not c or (not c.simdiki and not c.sira):
        await etk.response.send_message("Sıra boş.", ephemeral=True)
        return
    satirlar = []
    if c.simdiki:
        satirlar.append(f"**Şimdi:** {c.simdiki.etiket}\n")
    for i, p in enumerate(list(c.sira)[:15], 1):
        satirlar.append(f"`{i}.` {p.etiket}")
    if len(c.sira) > 15:
        satirlar.append(f"... ve {len(c.sira) - 15} parça daha")
    toplam = sum(p.sure or 0 for p in c.sira)
    e = discord.Embed(title=f"📃 Sıra ({len(c.sira)} parça, {sure_yaz(toplam)})", description="\n".join(satirlar)[:4000], color=0x5865F2)
    e.set_footer(text=f"Döngü: {c.dongu} · Ses %{int(c.ses * 100)}")
    await etk.response.send_message(embed=e)


@bot.tree.command(name="simdi", description="Şu an çalan parçayı gösterir")
async def simdi(etk: discord.Interaction):
    c = bot.calarlar.get(etk.guild_id or 0)
    if not c or not c.simdiki:
        await etk.response.send_message("Şu an bir şey çalmıyor.", ephemeral=True)
        return
    await etk.response.send_message(embed=c.simdi_embed())


@bot.tree.command(name="duraklat", description="Çalmayı duraklatır")
@app_commands.check(yetkili_mi)
async def duraklat(etk: discord.Interaction):
    c = await _ses_kanalini_kontrol(etk)
    if c and c.vc and c.vc.is_playing():
        c.vc.pause()
        await etk.response.send_message("⏸️ Duraklatıldı. Devam için `/devam`.")
    elif c:
        await etk.response.send_message("Şu an çalan bir şey yok.", ephemeral=True)


@bot.tree.command(name="devam", description="Duraklatılan parçayı sürdürür")
@app_commands.check(yetkili_mi)
async def devam(etk: discord.Interaction):
    c = await _ses_kanalini_kontrol(etk)
    if c and c.vc and c.vc.is_paused():
        c.vc.resume()
        await etk.response.send_message("▶️ Devam ediyor.")
    elif c:
        await etk.response.send_message("Duraklatılmış bir şey yok.", ephemeral=True)


@bot.tree.command(name="ses", description="Ses seviyesi (0-150, varsayılan 60)")
@app_commands.check(yetkili_mi)
async def ses(etk: discord.Interaction, seviye: app_commands.Range[int, 0, 150]):
    c = await _ses_kanalini_kontrol(etk)
    if not c:
        return
    c.ses = seviye / 100
    if c.vc and isinstance(c.vc.source, discord.PCMVolumeTransformer):
        c.vc.source.volume = c.ses
    await etk.response.send_message(f"🔉 Ses seviyesi: %{seviye}")


@bot.tree.command(name="karistir", description="Sırayı karıştırır")
@app_commands.check(yetkili_mi)
async def karistir(etk: discord.Interaction):
    c = await _ses_kanalini_kontrol(etk)
    if not c:
        return
    liste = list(c.sira)
    random.shuffle(liste)
    c.sira = deque(liste)
    await etk.response.send_message(f"🔀 {len(liste)} parça karıştırıldı.")


@bot.tree.command(name="cikar", description="Sıradan bir parçayı çıkarır")
@app_commands.describe(numara="/sira listesindeki numara")
@app_commands.check(yetkili_mi)
async def cikar(etk: discord.Interaction, numara: app_commands.Range[int, 1, 10000]):
    c = await _ses_kanalini_kontrol(etk)
    if not c:
        return
    if numara > len(c.sira):
        await etk.response.send_message(f"Sırada {len(c.sira)} parça var.", ephemeral=True)
        return
    p = c.sira[numara - 1]
    del c.sira[numara - 1]
    await etk.response.send_message(f"🗑️ Çıkarıldı: **{p.baslik}**")


@bot.tree.command(name="temizle", description="Sırayı boşaltır (çalan parça devam eder)")
@app_commands.check(yetkili_mi)
async def temizle(etk: discord.Interaction):
    c = await _ses_kanalini_kontrol(etk)
    if not c:
        return
    n = len(c.sira)
    c.sira.clear()
    await etk.response.send_message(f"🧹 Sıradaki {n} parça silindi.")


@bot.tree.command(name="dongu", description="Tekrar modu")
@app_commands.choices(mod=[
    app_commands.Choice(name="Kapalı", value="kapalı"),
    app_commands.Choice(name="Bu parçayı tekrarla", value="parça"),
    app_commands.Choice(name="Tüm sırayı tekrarla", value="sıra"),
])
@app_commands.check(yetkili_mi)
async def dongu(etk: discord.Interaction, mod: app_commands.Choice[str]):
    c = await _ses_kanalini_kontrol(etk)
    if not c:
        return
    c.dongu = mod.value
    await etk.response.send_message(f"🔁 Döngü: **{mod.name}**")


@bot.tree.command(name="durdur", description="Çalmayı durdurur, sırayı siler ve kanaldan çıkar")
@app_commands.check(yetkili_mi)
async def durdur(etk: discord.Interaction):
    if etk.guild is None or etk.guild.voice_client is None:
        await etk.response.send_message("Zaten bir ses kanalında değilim.", ephemeral=True)
        return
    c = bot.calarlar.get(etk.guild.id)
    if c:
        await c.kapat()
    else:
        await etk.guild.voice_client.disconnect(force=False)
    await etk.response.send_message("⏹️ Durdurdum, kanaldan çıktım.")


@bot.event
async def on_voice_state_update(uye: discord.Member, once: discord.VoiceState, sonra: discord.VoiceState):
    if bot.user and uye.id == bot.user.id:
        if sonra.channel is None:  # bot atıldı / bağlantı koptu
            c = bot.calarlar.get(uye.guild.id)
            if c:
                await c.kapat()
        return
    vc = uye.guild.voice_client
    if vc and vc.channel and once.channel == vc.channel:
        await asyncio.sleep(30)  # biri kısa süreliğine çıkıp girebilir
        vc = uye.guild.voice_client
        if vc and vc.channel and not [u for u in vc.channel.voice_states if u != bot.user.id]:
            c = bot.calarlar.get(uye.guild.id)
            if c:
                await c._duyur("👋 Kanalda kimse kalmadı, çıkıyorum.")
                await c.kapat()
            else:
                await vc.disconnect(force=False)


# ---------------------------------------------------------------- komut satırı


def test_et(sorgu: str):
    print(f"FFmpeg: {FFMPEG}\nDeno:   {DENO or 'YOK'}\n")
    parcalar, ad = linki_coz(sorgu)
    print(f"Liste: {ad}" if ad else "", f"{len(parcalar)} parça bulundu")
    for p in parcalar[:5]:
        print(f"  - {p.baslik} ({sure_yaz(p.sure)}) {p.sayfa}")
    if parcalar:
        akisi_coz(parcalar[0])
        print(f"\nİlk parçanın ses adresi alındı: {parcalar[0].akis[:90]}...")
        print("Tamam, bu link botta çalışır.")


def main():
    ap = argparse.ArgumentParser(description="Linkten müzik çalan Discord botu")
    ap.add_argument("--test", metavar="LINK", help="Discord'a bağlanmadan bir linki çözmeyi dene")
    args = ap.parse_args()
    if args.test:
        test_et(args.test)
        return
    token = TOKEN
    if not token or token == "buraya_bot_tokenini_yapistir":
        if sys.stdin.isatty():
            token = ilk_kurulum()
        else:
            raise SystemExit("DISCORD_TOKEN ayarlı değil (.env dosyasına ya da ortam değişkenine yaz).")
    discord.utils.setup_logging(level=logging.INFO)
    try:
        bot.run(token, log_handler=None)
    except discord.LoginFailure:
        raise SystemExit("Token geçersiz. .env dosyasındaki DISCORD_TOKEN'ı kontrol et.")


def env_yaz(anahtar: str, deger: str):
    satirlar = []
    if os.path.exists(ENV_DOSYASI):
        with open(ENV_DOSYASI, encoding="utf-8") as f:
            satirlar = [s for s in f.read().splitlines() if not s.startswith(anahtar + "=")]
    satirlar.append(f"{anahtar}={deger}")
    with open(ENV_DOSYASI, "w", encoding="utf-8") as f:
        f.write("\n".join(satirlar) + "\n")


def ilk_kurulum() -> str:
    global GUILD_ID
    print("Discord Developer Portal > uygulaman > Bot > Reset Token ile aldığın tokeni yapıştır.")
    token = ""
    while not token:
        token = input("Bot tokeni: ").strip().strip('"')
    env_yaz("DISCORD_TOKEN", token)
    sunucu = input("Sunucu ID (isteğe bağlı, Enter ile geç): ").strip()
    if sunucu.isdigit():
        env_yaz("GUILD_ID", sunucu)
        GUILD_ID = sunucu
    return token


if __name__ == "__main__":
    main()
