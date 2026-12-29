# MCP-CORE Personal

[English](README.md) · [Web sitesi](https://mcpcorestudio.com/) · [İndir](https://github.com/0xaci/mcp-core-personal/releases/latest) · [Sürüm notları](CHANGELOG.md)

[![CI](https://github.com/0xaci/mcp-core-personal/actions/workflows/ci.yml/badge.svg)](https://github.com/0xaci/mcp-core-personal/actions/workflows/ci.yml)

**Windows'ta MCP sunucularını çalıştırmanın kolay yolu.** Sunucuyu bulun, Kur'a
basın; Claude, Cursor, VS Code veya Codex'i tüm sunucularınıza tek bir yerel
adresle bağlayın. JSON düzenlemek, terminal açmak veya hesap oluşturmak gerekmez.

![Bir MCP sunucusunun kurulması ve Claude Desktop'a bağlanması](docs/media/demo.gif)

**[Windows için indir](https://github.com/0xaci/mcp-core-personal/releases/latest)**
(ücretsiz, MIT lisanslı) · ya da [kaynaktan çalıştırın](#kaynaktan-çalıştırma)

## Neden kullanmalı?

| Onsuz | MCP-CORE ile |
| --- | --- |
| Her uygulama ve her sunucu için JSON veya TOML dosyası düzenlersiniz | Her uygulamaya tek kayıt eklenir: `http://localhost:8787/mcp` |
| Node.js, Python ve uv'yi kendiniz kurarsınız | Uygulama bunları kendi klasörüne kurar ve günceller |
| Sunucu hata verir, AI uygulaması pek bir şey söylemez | Loglar, canlı tool çağrıları, süreler ve hatalar tek yerdedir |
| Güncelleme sunucuyu bozar | Başarısız güncelleme son çalışan sürüme döner |

Windows'ta birden fazla AI uygulaması ya da ikiden, üçten fazla MCP sunucusu
kullanıyorsanız işinize yarar. Tek uygulamada tek sunucu kullanıyorsanız ayar
dosyasını elle düzenlemek daha basittir. macOS ve Linux desteklenmez.

## Özellikler

- **Katalog:** 42 önerilen sunucu; ayrıca resmi MCP Registry ve Smithery içinde arama.
- **Manuel kurulum:** komut, paket, Docker tarifi veya `server.json` adresini
  tarayın, kurmadan önce inceleyin.
- **AI uygulaması bağlantıları:** istemci yapılandırmasını sizin için yazar,
  önce mevcut dosyayı yedekler.
- **Tool hareketleri:** canlı tool çağrıları, süreler ve hatalar; CSV ve JSON olarak indirilebilir.
- **Power-Boost:** desteklenen MCP sunucularına isteğe bağlı ek araçlar.
- **Yerel veri:** ayarlar, kimlik bilgileri ve geçmiş bilgisayarınızda kalır.
- **Türkçe ve İngilizce** arayüz.

## Kurulum

Windows 10/11 x64 gerekir. Kurulum dosyasını
[GitHub Releases](https://github.com/0xaci/mcp-core-personal/releases/latest)
sayfasından indirin. Dosya kod imzası taşımadığı için Windows uyarı gösterebilir;
SHA-256 değerini sürüm notlarındakiyle karşılaştırın.

## Kaynaktan çalıştırma

Python 3.11 veya üzeri yeterlidir; çekirdeğin üçüncü taraf Python bağımlılığı yoktur.

```powershell
git clone https://github.com/0xaci/mcp-core-personal.git
cd mcp-core-personal
py run.py
```

Panel `http://127.0.0.1:8787/` adresinde, port doluysa sonraki boş portta açılır.
`--port`, `--no-browser` ve `--lang tr|en` seçenekleri kullanılabilir. Ayrı bir
veri klasörü için `MCPCORE_HOME` değişkenini ayarlayın.

Derleme adımları [İngilizce README](README.md#build) içindedir. Ayrıca bkz.
[Hızlı başlangıç](docs/user/QUICKSTART_TR.md) ·
[Katkı rehberi](CONTRIBUTING.md) · [Güvenlik](SECURITY.md)

## Geliştirmeye destek olun

MCP-CORE Personal ücretsizdir; gelişmesine siz de destek olabilirsiniz:

- **Depoya yıldız verin**, daha çok kişi projeyi bulsun.
- **[Hata bildirin veya özellik önerin](https://github.com/0xaci/mcp-core-personal/issues).**
- **Katkıda bulunun:** kod, test, çeviri veya dokümantasyon için
  [katkı rehberine](CONTRIBUTING.md) bakın.
- **Projeyi paylaşın**, Windows'ta MCP kullananlara ulaştırın.

## Yapay zekâ ile geliştirildi

Bu proje büyük ölçüde Claude ve Codex gibi yapay zekâ kodlama asistanlarıyla,
insan yönlendirmesi altında geliştirildi. Buna kod, testler ve dokümantasyon
dahildir. Otomatik test paketi bulunur ancak kod bağımsız bir güvenlik
denetiminden geçmedi; hassas ortamlarda kullanmadan önce inceleyin.

Herkese açık depo temiz bir kopyayla başlar; önceki geliştirme geçmişi dahil değildir.

## Lisans

[MIT](LICENSE.txt) © 2026 MCP-CORE Studio. Uygulama üzerinden kurulan MCP
sunucuları ve runtime'lar kendi lisanslarına tabidir. Ürün adları ve tarayıcı
logoları sahiplerine aittir; bu projenin onlarla bir bağlantısı yoktur.
