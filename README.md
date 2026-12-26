# Pogo

Mac ve Windows arasında tek klavye, tek mouse, ortak kopyala-yapıştır (yazı ve dosya).
Bilgisayarlar aynı ağda doğrudan konuşur; bağlantı eşleşme koduyla şifrelenir.

## İndir

[Son sürüm](https://github.com/usoGT/pogo/releases/latest):

- **Windows:** `Pogo-Setup.exe`
- **Mac (M serisi):** `Pogo-mac-arm64.dmg`, **Mac (Intel):** `Pogo-mac-x86_64.dmg`.
  Aç, Pogo'yu Uygulamalar'a sürükle.

Yeni sürüm çıkınca uygulamanın altında **Güncelle** düğmesi belirir.

## Kullanım

1. Birinde **Kod göster**, diğerinde **Kod gir** seç.
2. Listeden bilgisayarı seç, kodu yaz, **Bağlan**.
3. Üstteki ekranlara tıklayarak sağ/sol yerleşimini değiştir, sonra imleci o kenara götür.

- Acil çıkış: Ctrl+Alt+Esc (Mac'te Control+Option+Esc)
- Windows'taki Ctrl, Mac'te Cmd olur (tersi de geçerli).
- Windows Güvenlik Duvarı sorarsa yalnızca Özel ağlara izin ver.
- Gelen dosyalar: İndirilenler/Pogo

## Bilinen sınırlar

- Windows'ta yönetici olarak açılmış pencereler ve UAC ekranı kontrol edilemez.
- Kopyala-yapıştır toplam 1 GB'a kadar dosya taşır. Klasörü önce zip yap.

## Geliştirme

    pip install -r requirements.txt
    python test_pogo.py
    python app.py

Yeni sürüm için `version.py` içindeki numarayı artırıp `main`'e gönder.
