# MCP-CORE Personal

[English](README.md) · [Web sitesi](https://mcpcorestudio.com/) · [İndir](https://github.com/0xaci/mcp-core-personal/releases/latest) · [Sürüm notları](CHANGELOG.md)

Windows için açık kaynaklı, yerel çalışan MCP (Model Context Protocol) kontrol
merkezi. MCP sunucularını bulun, kurun ve Claude, Cursor, VS Code, Codex gibi AI
uygulamalarını hepsine tek bir gateway adresiyle bağlayın.

![Pano](web%20page/assets/img/screens/dashboard.png)

## Özellikler

- **Katalog ve manuel kurulum:** birden fazla kaynakta arama yapın ya da komut,
  paket, Docker tarifi veya `server.json` adresini tarayıp kurmadan önce inceleyin.
- **Tek gateway:** kurulu tüm sunucular `http://localhost:8787/mcp` adresinden sunulur.
- **AI uygulaması bağlantıları:** istemci yapılandırmasını sizin için yazar,
  önce mevcut dosyayı yedekler.
- **Yönetilen runtime'lar:** gerektiğinde Node.js, Python ve uv kurar, günceller.
- **Tool hareketleri:** canlı tool çağrıları, süreler ve hatalar.
- **Güvenli güncelleme:** başarısız MCP güncellemesi son çalışan sürüme döner.
- **Power-Boost:** desteklenen MCP sunucularına isteğe bağlı ek araçlar.
- **Yerel veri:** hesap gerekmez; ayarlar, kimlik bilgileri ve geçmiş bilgisayarınızda kalır.
- **Türkçe ve İngilizce** arayüz.

## Kurulum

Windows 10/11 x64 gerekir. Kurulum dosyasını
[GitHub Releases](https://github.com/0xaci/mcp-core-personal/releases/latest)
sayfasından indirin. Dosya kod imzası taşımadığı için Windows uyarı gösterebilir;
SHA-256 değerini sürüm notlarındakiyle karşılaştırın.

Kurulum dosyası ve bu kaynak kod MIT lisanslıdır. Elinizdeki 2.1.1 kurulumu eski
kullanıcı sözleşmesini gösteriyorsa proje açık kaynak olmadan önce derlenmiştir;
güncel dosyayı indirin.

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
