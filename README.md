# sirenplus
Raspberry Pi OS için geliştirilmiş, sınırsız profil destekli, gerçek zamanlı ses yankı (echo) motoruna ve WAV/MP3 dışa aktarma özelliğine sahip erişilebilir siren sentezleyici uygulaması.

# Echo Ses Yankısı ve Siren Sesi Pro Plus

Raspberry Pi OS (ARM64) için Python ve GTK3 kullanılarak geliştirilmiş; sınırsız profil desteğine, gerçek zamanlı ses yankı (echo) motoruna ve WAV/MP3 ses dosyası dışa aktarma özelliğine sahip erişilebilir siren sentezleyici uygulamasıdır.

## Temel Özellikler

* **Sınırsız Profil Yönetimi:** Özel siren frekanslarını, hızlarını ve yankı ayarlarını sınırsız sayıda profil olarak kaydetme, güncelleme ve silme imkânı sunar.
* **Gelişmiş Ses Yankı (Echo) Motoru:** Kısa oda, tünel, stadyum ve kanyon yankı ön ayarlarının yanı sıra gecikme süresi (saniye) ve sönümleme oranını hassas şekilde yapılandırma olanağı sağlar.
* **Çoklu Siren Çalışma Modları:** Yükselen-Alçalan (Wail), Hızlı Dalgalı (Yelp), Sürekli Yükselen (Rising), Sürekli Alçalan (Falling) ve Çift Tonlu Acil Durum (Hi-Lo) modlarını destekler.
* **WAV ve MP3 Dışa Aktarma:** Oluşturulan yankılı siren profillerini belirlenen saniye süresi boyunca kayıpsız `.wav` veya `.mp3` ses dosyası olarak diske kaydeder.
* **Tam Erişilebilirlik:** GTK3 arayüz bileşenleri ve Orca ekran okuyucu ile tam uyumlu olacak şekilde tasarlanmıştır.

## Kurulum

### 1. RaspiApps Mağazası Üzerinden Kurulum
Uygulamayı **RaspiApps** mağazası içerisinden tek tıkla kurabilir ve güncelleyebilirsiniz.

### 2. Doğrudan `.deb` Paketi ile Kurulum
Terminali açarak aşağıdaki komutları sırasıyla çalıştırınız:

```bash
wget [https://github.com/raspiapps/sirenplus/releases/download/v1.0.0/sirenplus_1.0.0_all.deb](https://github.com/raspiapps/sirenplus/releases/download/v1.0.0/sirenplus_1.0.0_all.deb)
sudo apt update
sudo apt install -y ./sirenplus_1.0.0_all.deb
rm -f sirenplus_1.0.0_all.deb