# Fiso — Pemilah Foto Otomatis

Aplikasi desktop 100% lokal (offline) berbasis **Python 3.10+ & PySide6** untuk memilah ribuan foto secara otomatis tanpa internet.

[![Download Fiso untuk Windows (.exe)](https://img.shields.io/badge/Download-Fiso%20(.exe)%20untuk%20Windows-2563EB?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/YotaGod/Fiso/releases/latest)

### Cara Pakai untuk Pengguna Umum (Tanpa Instalasi Python)
1. Klik tombol biru **Download Fiso (.exe) untuk Windows** di atas.
2. Pada halaman **Releases**, unduh file `Fiso.exe` di bagian **Assets**.
3. Klik ganda `Fiso.exe` → pilih **Folder Foto** Anda → klik **Mulai Pindai**. *(Jika muncul peringatan Windows SmartScreen, klik **More info** → **Run anyway**.)*

## Fitur Utama
- **Format yang Didukung:** JPEG, PNG, WebP, BMP, TIFF, serta format modern **HEIC/HEIF** (`pillow-heif`) dan **AVIF**.
- **Pasangan RAW & XMP Pendamping:** file RAW (`.CR2`, `.CR3`, `.NEF`, `.ARW`, `.DNG`, `.ORF`, `.RW2`, `.RAF`, `.PEF`, `.SRW`) dan *sidecar* `.XMP` (termasuk konvensi `.ARW.xmp`) otomatis ikut disalin/dipindah dan di-undo bersama JPEG pasangannya. Kegagalan menyalin/memindah file pendamping dilaporkan terpisah di dialog akhir (termasuk peringatan keras bila RAW tertinggal di folder sumber pada mode Pindahkan).
- **Subfolder Tanggal (`Kategori/YYYY-MM-DD/`):** opsi di Pengaturan Lanjutan untuk mengelompokkan hasil berdasarkan tanggal EXIF/file.
- **Penyimpanan Preferensi (`QSettings`):** folder sumber/hasil, mode aksi, preset, kategori aktif, dan opsi lanjutan tersimpan otomatis antar sesi.
- **Pratinjau Aman, Lightbox & Banding Duplikat:**
  - Pintasan keyboard di Lightbox: `←`/`→` (geser foto), `1`–`4` (pindah kategori), `X`/`Spasi` (kecualikan/sertakan), `Esc` (tutup).
  - Memindahkan foto ke kategori yang tidak dicentang di Pengaturan memberi peringatan jelas pada kartu, Lightbox, dan dialog konfirmasi (serta menawarkan sekali untuk mengaktifkan kategori tersebut pada sesi ini).
  - Klik ganda foto duplikat membuka **Dialog Perbandingan Duplikat** berdampingan lengkap dengan tombol **Tukar** untuk mengganti foto utama (*Primary*).
- **Integrasi & Akses Hasil:** tombol **"Buka Folder Hasil"** pada dialog selesai, **Ekspor CSV**, serta **Salin Daftar 'Bagus'** untuk filter teks Adobe Lightroom / Capture One.

## Kategori Pemilahan
- **Bagus:** Foto tajam (rasio ≥ 30), resolusi ≥ 720 px, terang cukup, dan warna seimbang.
- **Cukup:** Foto dengan kualitas standar yang masih layak disimpan (rasio 5,3–30).
- **Buram (Blur):** Foto goyang atau gagal fokus tingkat sedang (rasio 3,0–5,3).
- **Sangat Buram:** Foto yang hampir kehilangan detail (rasio < 3,0).
- **Duplikat:** Foto kembar/beruntun (burst) yang terdeteksi setelah klasifikasi.
- **Screenshot:** Tangkapan layar, dideteksi dari nama file dan EXIF `Software`.
- **Tidak Terbaca:** File rusak/korup (otomatis dikecualikan agar tidak ikut dipindah).

Folder hasil scan lama (`Duplikat & Screenshot`, `Buram (Blur)`) tetap dilewati saat scan ulang supaya tidak terbaca sebagai foto baru.

## Instalasi
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Menjalankan Aplikasi
```powershell
python main.py
```

## Alur Aman saat Pemakaian Pertama
1. **Pilih "Salin" (default).** File asli tetap di tempatnya, jadi kesalahan klasifikasi tidak menghilangkan foto. Setelah hasilnya dipercaya, baru pilih "Pindahkan".
2. **Aktifkan hanya "Sangat Buram"** di layar kategori saat pemakaian pertama agar lebih aman; folder **Buram (Blur)** menjadi tempat foto yang berbatasan dengan Cukup.
3. **Periksa tab "Buram" sebelum menghapus folder hasil.** Dialog konfirmasi kini menampilkan jumlah per kategori dan memperingatkan bila ada foto di pita Buram.
4. **Jika salah, gunakan "Batalkan Perubahan Terakhir (Undo)"** di Pengaturan Lanjutan. Aplikasi tidak pernah menghapus file.

## Build `.exe` Mandiri
```powershell
python tools/make_icon.py   # opsional: membangun ulang assets/app.ico
python build_exe.py
```
`build_exe.py` menyertakan ikon aplikasi (`assets/app.ico`), metadata versi Windows (`assets/version_info.txt`), dan modul `pillow_heif` (`--collect-all=pillow_heif`). Hasil executable tersedia di `dist\Fiso.exe`.

## Menjalankan Test & Linter
```powershell
pip install -r requirements-dev.txt
pytest -q
ruff check
```

## Kalibrasi & Evaluasi Akurasi
> **Catatan:** Dataset sintetis dari `tools/make_dataset.py` hanya untuk **smoke test**, bukan bukti akurasi sebenarnya pada foto dunia nyata.

Ketajaman dinilai pada **skala analisis 1024 px**, dengan `sigma_eff` menormalkan gambar yang lebih kecil agar rasionya sebanding. Dua batas yang dipakai:

| Kategori | Rasio ketajaman | Setara blur @1024 |
|---|---|---|
| **Sangat Buram** | < 3,0 | ≥ 3 px |
| **Buram (Blur)** | 3,0 – 5,3 | ± 1,5–3 px |
| **Cukup** | ≥ 5,3, tetapi belum lolos semua gerbang Bagus | < 1,5 px |
| **Bagus** | ≥ 30 + resolusi ≥ 720 px, pencahayaan 45–215, kontras ≥ 20, piksel ekstrem ≤ 20% | tajam |

Ambang batas `3,0` dan `5,3` dikalibrasi untuk memisahkan foto yang hampir kehilangan detail (**Sangat Buram**), blur sedang (**Buram**), dan foto yang masih layak disimpan (**Cukup**). Foto 1920×1200 dengan blur radius 3 baru setara 1,6 px pada skala analisis, jadi masuk pita **Buram**, bukan Sangat Buram; untuk mengujinya sebagai Sangat Buram, radius harus diskalakan ke ukuran foto.

1. **Siapkan dataset 3 kelas v2 (split train/test + manifest):**
   ```powershell
   python tools/make_dataset.py --src "C:\Windows\Web" --out dataset
   python tools/validate_dataset.py dataset\train
   python tools/validate_dataset.py dataset\test
   ```
   Struktur output: `dataset/train/{bagus,cukup,buram}/`, `dataset/test/{bagus,cukup,buram}/`, `dataset/duplikat/`, dan `dataset/manifest.csv`. Satu sumber gambar hanya berada di satu split (60/40) dan satu kelas; `cukup` dibagi 50/50 antara `cukup-blur` (1.5 px @1024) dan `cukup-gelap` (~0.42x kecerahan).
   - **Keterbatasan:** dataset ini tetap sintetis (crop dari sumber yang sama dalam satu kelas) dan belum menggantikan foto kamera berlabel nyata. Kenaikan dari dataset lama (`0.762`) ke baseline dataset baru (**A -> B**) berasal dari koreksi label (dataset lama menaruh wallpaper gelap ke kelas `bagus`), **bukan** dari perubahan algoritma. Perbaikan algoritma murni diukur sebagai **C - B** pada test split.
2. **Evaluasi akurasi** (train, test, dan duplicates):
   ```powershell
   python tools/evaluate.py dataset\train
   python tools/evaluate.py dataset\test
   python tools/evaluate.py dataset --mode duplicates
   ```
   Dedup dimatikan di mode ketajaman supaya foto blur/crop dari sumber yang sama tidak dihitung sebagai duplikat.
3. **Evaluasi tingkat blur berlabel:**
   ```powershell
   python tools\evaluate_levels.py
   ```
   Menampilkan matriks konfusi tiga tingkat (**Sangat Buram**, **Buram (Blur)**, **Cukup**), precision/recall/F1 per kategori, dan menyimpan daftar salah klasifikasi ke `salah_tingkat_blur.csv`.
4. **Kalibrasi ambang ketajaman di TRAIN saja** (wajib **3 kelas** `bagus`, `cukup`, `buram` dengan minimal **20 foto per kelas**):
   ```powershell
   python tools/calibrate.py --bagus "dataset\train\bagus" --cukup "dataset\train\cukup" --buram "dataset\train\buram"
   python -m tools.calibrate --show
   ```
   - Selama `core/calibration.json` belum ada, ambang fallback di `core/models.py` tetap aktif (`sangat_buram_ratio` 3,0, `blur_ratio` 5,3, `good_ratio` 30,0).
   - `blur_ratio` adalah batas **Buram ↔ Cukup**. Kalibrasi menolak menulis `blur_ratio` yang ≤ `sangat_buram_ratio` supaya kategori "Buram" tidak kosong. `sangat_buram_ratio` tetap 3,0 sampai ada ≥20 foto berlabel "sangat buram".
   - *(Opsional: atur `FISO_CALIBRATION_PATH` untuk menentukan lokasi `calibration.json` di luar folder aplikasi; `FILT_CALIBRATION_PATH` tetap didukung).*
5. **Snapshot Korpus Pengunci Regresi:**
   `tests/data/korpus_snapshot.json` menyimpan rasio dan kategori saat ini pada korpus `C:\Windows\Web` sebagai **pengunci regresi** (bukan kebenaran mutlak). Untuk memperbarui snapshot setelah perubahan yang disengaja, jalankan:
   ```powershell
   python tools/snapshot_korpus.py --root "C:\Windows\Web" --write
   ```
   lalu tinjau perubahannya sebelum di-commit.

## Keterbatasan yang Terukur

Angka di bawah diukur pada 37 foto asli `C:\Windows\Web` (skala analisis 1024 px) dan varian sintetis dari satu foto yang sama. Ini alasan program belum bisa "sempurna"; semuanya batas metode, bukan bug yang belum diperbaiki.

| Kasus | Rasio terukur | Keputusan | Penyebab |
|---|---|---|---|
| Buram 6 px + noise sensor σ=8 | 413,5 | Cukup | Noise menaikkan energi frekuensi tinggi; buram yang berisik terlihat "tajam" |
| Motion blur 11 px / 21 px | 12,9 / 8,1 | Cukup | Buram satu arah hanya menghapus detail pada satu sumbu, rasio isotropik tidak menangkapnya |
| Foto 256 px diperbesar 4× | 3,0 | Buram | Batas ambang; upscale tidak menambah detail asli |
| Foto tajam 1024×640 | 111,0 | Cukup | Gerbang resolusi `min(width,height) >= 720` (dimensi kualitas terpisah dari ketajaman) |
| `img35` / `img102` / `img34` | 26,6 / 30,7 / 32,9 | Cukup / Bagus / Bagus | Ketiganya dalam ±20% dari `good_ratio` 30, jadi label mudah berubah |

**Akurasi empat tingkat pada data uji berlabel (1.050 foto):** `865/1.050` (`82,4%`). Per kategori: **Sangat Buram** presisi `0,860` / recall `0,897` (F1 `0,878`); **Buram (Blur)** `0,776` / `0,674` (F1 `0,722`); **Cukup** `0,827` / `0,900` (F1 `0,862`). Dari `185` kesalahan, semuanya jatuh ke tetangga terdekat (`36` Sangat Buram→Buram, `48` Buram→Sangat Buram, `66` Buram→Cukup, `32` Cukup→Buram, `3` Cukup→Sangat Buram), bukan lompatan dua tingkat.

Catatan lain:

- **File RAW tanpa pasangan JPEG tidak dianalisis:** aplikasi membaca gambar standar (JPEG, PNG, HEIC/HEIF, AVIF, WebP, BMP, TIFF) dan memperlakukan file RAW/XMP sebagai pendamping JPEG. Jika folder hanya berisi file RAW (`.DNG`, `.CR3`, `.ARW`, dll.) tanpa JPEG, pemindaian berhenti dengan dialog **"Hanya Ditemukan File RAW"**.
- **Folder album bernama kategori saat Folder Hasil = Folder Foto:** jika Folder Hasil sama dengan Folder Foto (default), subfolder di level teratas sumber yang kebetulan bernama sama dengan folder kategori aplikasi (`Bagus`, `Cukup`, `Buram (Blur)`, `Sangat Buram`, `Duplikat`, `Screenshot`, `Tidak Terbaca`, dll.) akan dilewati agar hasil sortir sebelumnya tidak terpindai ulang. Gunakan Folder Hasil terpisah bila Anda memiliki album asli dengan nama-nama tersebut.
- **Cabang motion blur terarah dicabut:** detektor anisotropi 4-arah yang sempat diuji hanya menambah 1 kecocokan bersih (`865` → `866` dari `1.050`): memang menyelamatkan `9` foto **Buram** dari Cukup, tetapi sekaligus mendorong `8` foto tajam **Cukup** masuk ke **Buram (Blur)** (`32` → `40`), sehingga dicabut demi keamanan foto tajam.
- **Pemisah Buram ↔ Cukup adalah plafon metode:** AUC Buram-vs-Cukup `0,906` pada data uji 380 px. Ambang `5,3` menangkap `236/350` foto Buram (`67,4%`) dengan konsekuensi `32/350` foto Cukup (`9,1%`) ikut **Buram**. Menaikkan ambang menukar recall Buram dengan false positive Cukup; menurunkannya mengembalikan masalah awal (mayoritas Buram masuk Cukup).
- **Foto 380 px tidak akan pernah "Bagus":** gerbang `good_min_dimension` 720 px menolak semuanya, jadi semua foto tajam 380 px berhenti di "Cukup". Menurunkan gerbang ini akan membuat thumbnail buram ikut naik dan mengubah korpus 12/20/5; itu sebabnya dibiarkan.
- **Screenshot:** hanya dideteksi dari nama file dan EXIF `Software`. Aturan lama "PNG + resolusi layar persis" dibuang karena ekspor foto 4K/1080p tanpa EXIF ikut tertangkap, dan aplikasi **memindahkan** file ke folder kategori. Screenshot bernama generik (`image.png`) sekarang lolos sebagai foto biasa; itu sengaja dipilih karena lebih aman daripada memindahkan foto asli. Isi gambar tidak bisa dipakai sebagai pembeda: simulasi UI dan wallpaper 4K sama-sama punya ~53% blok datar.
- **Deteksi wajah / rescue dihapus:** jalur penyelamat wajah dihapus karena `sharpness_ratio` pada ROI kecil tidak stabil (terukur `0.00` pada checkerboard tajam dengan `lap = 5278.8` karena `lf < 0.05`; pada wajah `1.4%` frame terukur `3.96` dengan MAD vs `51.81` tanpa MAD; tanpa noise-floor wajah buram berisik memberi ratio `370.19`, sementara wajah `1.4%` frame pada latar blur merata mengerek rasio global menjadi `26.64`). Konsekuensinya, foto potret bokeh (latar buram, wajah tajam) dinilai dari rasio global dan dapat masuk kategori **Buram/Sangat Buram** — lebih aman dibanding berisiko menyelamatkan foto buram saat file dipindahkan.
- **Dataset sintetis:** `dataset` hasil `make_dataset.py` hanya smoke test. Dataset v2 (`dataset/train`, `dataset/test`) labelnya tidak valid — sebagian foto buram masuk `cukup` — dan kalibrasi darinya ditolak karena mengubah korpus 12/20/5 menjadi 18/18/1 (skema lama). Akurasi 0,762 dari dataset itu **bukan** ukuran kualitas aplikasi; ia hanya menguji bahwa pipeline berjalan.
- **Kalibrasi ulang:** memperbaiki noise/motion blur butuh metrik baru (mis. estimasi noise + analisis arah) dan **wajib** dikalibrasi pada ≥20 foto berlabel per kelas. Ambang 3,0/5,3 dihitung dari 1.050 foto 380 px berlabel + korpus 37 foto 1024 px, bukan dari dataset sintetis.
