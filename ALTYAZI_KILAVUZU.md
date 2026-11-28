# v2.7 yeni seçenek: Konuşmanın anlamını gözeten ücretsiz yerel çeviri

**Çeviri yöntemi → Yerel AI (Ollama • bağlamsal)**, günlük İngilizce, röportaj, teknik eğitim, oyun ve finans gibi farklı konularda bağlama uygun Türkçe üretmeye çalışır. Eski ICT sözlüğünü her içeriğe zorlamaz. Argos daha hızlı/hafif olabilir ama genellikle daha kelimesi kelimesinedir.

Kurulum (ev bilgisayarı / Windows):

```cmd
winget install --id Ollama.Ollama -e
ollama pull qwen3:14b
```

Ollama'yı ilk yükledikten sonra CMD'yi yeniden aç. Qwen3 14B indirme boyutu yaklaşık 9.3 GB'dir. Ollama arka planda açık olmalı.

Video Downloader'ı yeniden başlatıp **Türkçe** ve **Yerel AI (Ollama • bağlamsal)** seç. 30 saniyelik önizleme çevirisini test et; sonra tam SRT üret.

İlk kullanımda GPU belleği ve diskte yeterli yer gerekir. Uzun videoların çevrilmesi uzun sürebilir. İnternet bağlantısı modelin ilk indirilmesi ve YouTube altyazısı alınırken gerekir; model çeviriyi yerel yapar.

Daha hafif model (isteğe bağlı): `ollama pull qwen3:8b`, programın açılacağı CMD'de `set YTD_OLLAMA_MODEL=qwen3:8b` ve ardından ` .\.venv\Scripts\python.exe app.py `.

**Önemli:** Otomatik İngilizce altyazı hatalıysa daha iyi LLM de bazı kelimeleri yanlış yorumlayabilir. Kaynakta hiç altyazı yoksa bu sürüm ses tanıma yapmaz. Çevirinin doğru olacağı garanti edilmez.

---

# YouTube Video Downloader v2.3 — AI altyazı rehberi

## Ne yapar?

- Bir videonun **İngilizce manuel veya otomatik altyazısını** yt-dlp ile indirir.
- **Türkçe, Almanca, Fransızca, İspanyolca, İtalyanca, Portekizce** dillerine AI çeviri sağlar. Orijinal İngilizce altyazıyı da kaydedebilir.
- İndirme sırasında çeviri seçiliyse video tamamlandıktan sonra yanında `video_adı.tr.srt` gibi bir dosya oluşturur.
- **Kesit indirildiyse** SRT zamanlarını kesite göre 00:00'a taşır.
- Önizlemede seçtiğin konumun **30 saniyelik altyazısını** çevirip video penceresindeki koyu altyazı şeridinde eşzamanlı gösterir.
- **İndirilmiş videoyu oynat** ile yerel video dosyasını (geçici örnekten farklı olarak tam uzunlukta) uygulamada açar ve varsa yanındaki `.srt` dosyasını gösterir.
- **İndirilmiş videoya tam SRT hazırla** düğmesi, önceki sürümlerde indirdiğin videolar için videoyu **yeniden indirmeden** tüm İngilizce altyazıyı çevirerek yan dosya oluşturur.

## Ön koşullar

Programın mevcut `requirements.txt` kurulumuna ek olarak iki çeviri yönteminden **birini** seç:

### Seçenek A — Yerel AI (ücretsiz, önerilen ilk deneme)

Video Downloader'ın eski çalışan klasöründe CMD aç:

```cmd
.\.venv\Scripts\python.exe -m pip install -r requirements-ai-local.txt
```

İlk İngilizce → Türkçe çeviride Argos Translate ilgili dil modelini internetten indirip kurar (model 100 MB'dan büyük olabilir). Daha sonra model bilgisayarında çalışır. Uzun videolarda çeviri işlemciyle yapıldığından zaman alabilir. Kalite, bağlama duyarlı bulut modellerinden düşük olabilir. Teknik trading terimlerini örneklerle kontrol et.

### Seçenek B — OpenAI API (isteğe bağlı, ayrıca ücretli)

```cmd
.\.venv\Scripts\python.exe -m pip install -r requirements-ai-openai.txt
```

OpenAI API için **kendi API anahtarın** gerekir; ChatGPT Plus/Pro üyeliği otomatik olarak API kredisi vermez. Anahtarı kodun içine yazma ve sohbette paylaşma. Windows kullanıcı ortam değişkeni `OPENAI_API_KEY` olarak ayarlayıp CMD/uygulamayı yeniden aç; daha sonra **Çeviri yöntemi → OpenAI API (ücretli)** seç. Bu modda altyazı metni çeviri için OpenAI API'ye gönderilir ve kullanım ücretlendirilebilir. Anahtar uygulama ayarlarına kaydedilmez.

## Uygulama kullanımı

1. Uygulamanın ana ekranında **AI altyazı dili → Türkçe** seç.
2. **Çeviri yöntemi → Yerel AI (Argos)** veya OpenAI API seç.
3. Videoyu listeden aç. `Konumdan 30 sn önizle` ile örnek oynat. `AI altyazıyı hazırla (30 sn)` düğmesine bas: seçili konumdaki ilgili altyazılar çevrilir.
4. Tam video çevirisi için `Seçilenleri İndir` kullan. İşlem tamamlandığında video dosyası ve `.tr.srt` yan yana bulunur.
5. Önceden indirilmiş bir videon varsa onu önizleme penceresinde **İndirilmiş videoya tam SRT hazırla** ile dönüştürebilirsin (video yeniden indirilmez). Ardından `İndirilmiş videoyu oynat` ile yerel videoyu altyazıyla izle.
6. İstersen `.tr.srt` dosyasını VLC gibi SRT destekleyen medya oynatıcısında elle altyazı olarak yükle.

## Bilinen sınırlamalar

- Kaynak video **İngilizce manuel/otomatik altyazı sunmuyorsa** v2.3 kendi başına sıfırdan konuşma tanıma (Whisper) yapmaz. Videonun indirilmesi devam eder, ancak altyazı ayrı bir uyarı verir.
- YouTube altyazı istekleri zaman zaman kısıtlanabilir. `yt-dlp`/Deno güncel olmalıdır. Özel videolarda erişim sınırlaması devam eder.
- Yerel AI çevirisi ilk model indiriminde internet gerektirir; model/talep süresi uzun olabilir. Otomatik altyazılarda konuşma tanıma hataları çeviriye de yansır.
- SRT **ayrı dosyadır**; görüntüye gömülmüş, kalıcı yazı (hard subtitle) değildir.
- Önizlemede çevrilen altyazı sadece o sırada seçtiğin 30 saniyelik penceredir. Başka bölüme geçersen düğmeye yeniden bas. Tam `.srt` üretilmişse yerel dosya oynatımında tamamı okunur.
- Windows üzerinde gerçek YouTube indirme ve model kurulumu bu geliştirici ortamında denenemedi. Otomatik testler ağsız/parçalı testlerdir.

## Telif hakkı

Yalnızca indirme ve dönüştürme iznin bulunan içeriklerde kullan.
