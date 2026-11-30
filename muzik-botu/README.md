# Müzik Botu (linkten çalar)

Discord'da `/oynat` ile bir **YouTube / SoundCloud linki, oynatma listesi ya da şarkı adı** yazarsın, bot sesi internetten kendisi alıp ses kanalına çalar. Bilgisayarının sesine ihtiyacı olmadığı için **bir sunucuda (VPS) 7/24** çalışabilir. Windows'ta da çalışır.

> Ses Aktarıcı Bot (bilgisayar sesini aktaran) ayrı kalır; o sadece Windows'ta, senin bilgisayarında çalışabilir. İkisini aynı anda kullanacaksan Developer Portal'da müzik botu için **ayrı bir uygulama/token** oluştur.

## Komutlar

| Komut | Ne yapar |
|---|---|
| `/oynat link_veya_arama:` | Link, oynatma listesi ya da şarkı adı. Çalıyorsa sıraya ekler. |
| `/atla` | Çalan parçayı geçer |
| `/sira` | Sırayı gösterir |
| `/simdi` | Şu an çalanı gösterir |
| `/duraklat` / `/devam` | Duraklatır / sürdürür |
| `/ses seviye:` | 0-150 (varsayılan 60) |
| `/karistir` | Sırayı karıştırır |
| `/cikar numara:` | Sıradan bir parçayı siler |
| `/temizle` | Sırayı boşaltır |
| `/dongu` | Kapalı / bu parçayı tekrarla / tüm sırayı tekrarla |
| `/durdur` | Durdurur, sırayı siler, kanaldan çıkar |

Kanalda kimse kalmazsa 30 sn sonra, 5 dakika boyunca bir şey çalmazsa kendiliğinden çıkar.
Varsayılan olarak sunucudaki **herkes** kullanabilir. Kısıtlamak için `.env`'de `ALLOWED_ROLE=DJ` ya da `ALLOWED_USER_IDS=` kullan.

## Discord botu oluşturma

1. [Discord Developer Portal](https://discord.com/developers/applications) → **New Application**.
2. **Bot** → **Reset Token** → tokeni kopyala.
3. **OAuth2 → URL Generator**: Scopes `bot` + `applications.commands`; izinler `View Channels`, `Send Messages`, `Embed Links`, `Connect`, `Speak`. Alttaki linkle botu sunucuna ekle.

## A) Sunucuda çalıştırma (Linux VPS, önerilen)

Ubuntu/Debian bir VPS'te:

```bash
git clone https://github.com/turniphead0/my-apps.git
cd my-apps/muzik-botu
```

sonra:

```bash
cd ~/my-apps/muzik-botu
sudo bash kurulum-linux.sh        # python, ffmpeg, paketler, systemd servisi
nano .env                         # DISCORD_TOKEN= satırını doldur
sudo systemctl start muzik-botu
journalctl -u muzik-botu -f       # kayıtları izle ("Giriş yapıldı" görünce hazır)
```

Bot artık sunucu yeniden başlasa da kendiliğinden açılır. Durdurmak: `sudo systemctl stop muzik-botu`.

### Docker ile (alternatif)

```bash
cp .env.example .env && nano .env
docker compose up -d --build
docker compose logs -f
```

### Linki Discord'a bağlanmadan test et

```bash
.venv/bin/python muzik_botu.py --test "https://www.youtube.com/watch?v=..."
```

## B) Windows'ta çalıştırma (kurulumsuz paket)

`MuzikBotu.zip`'i aç → **BASLAT.bat**. İlk açılışta tokeni sorar. Bir linkin çalışıp çalışmadığını görmek için **LINK-TEST.bat**.

## YouTube "Sign in to confirm you're not a bot" derse

YouTube, veri merkezi (VPS) IP'lerini sık sık engeller. Ev internetinde genelde sorun olmaz. Sunucuda bu hatayı görürsen:

1. Bilgisayarında tarayıcıya **"Get cookies.txt LOCALLY"** eklentisini kur, YouTube'a (tercihen yedek bir hesapla) giriş yap.
2. youtube.com açıkken eklentiden **Export** ile `cookies.txt` indir.
3. Dosyayı sunucuda bot klasörüne koy ve `.env`'e `YTDLP_COOKIES=cookies.txt` yaz (Docker'da `veri/` klasörüne koyup `YTDLP_COOKIES=/app/veri/cookies.txt`).
4. Botu yeniden başlat.

Hâlâ olmazsa `YTDLP_PROXY=` ile bir ev (residential) proxy'si verilebilir. SoundCloud ve diğer siteler genelde engellenmez.

**Güncel tut:** YouTube sık değişir. Bir gün linkler çalışmazsa önce yt-dlp'yi güncelle:
`.venv/bin/pip install -U "yt-dlp[default]"` ve botu yeniden başlat (Docker'da `docker compose build --no-cache && docker compose up -d`).

## Nerede barındırılır?

- **Oracle Cloud Always Free** (ücretsiz, 7/24 VPS; kayıtta kredi kartı ister).
- **Ucuz VPS** (Hetzner, Contabo, DigitalOcean vb., ayda ~4-6 €).
- Evde sürekli açık bir bilgisayar / Raspberry Pi (YouTube engeli olmaz).

Spotify linkleri doğrudan çalmaz (Spotify ses akışı vermez); şarkı adını yazman yeterli, bot YouTube'da bulur.
