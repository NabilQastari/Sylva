# SYLVA

Windows-first background screen-aware AI assistant.
Secara default memakai **Antigravity CLI (`agy`)** dengan akun Antigravity yang sudah login di komputer ini (**tanpa perlu `GEMINI_API_KEY`**).

> **Instalasi di perangkat baru?** Lihat **[SETUP.md](SETUP.md)** — cukup arahkan AI agent (direkomendasikan **Antigravity**) untuk membaca `SETUP.md` dan melakukan setup otomatis.

## Shortcuts Default
- `Ctrl+Shift+Space` — Tangkap monitor aktif + UIA jendela fokus, lalu analisis otomatis (zero-prompt).
- `Ctrl+Alt+M` — Ganti mode (`Read-Only` -> `Hybrid` -> `Full Action`) dengan notifikasi Toast.
- `Ctrl+Alt+P` — Buka Quick Prompt Bar untuk memberi instruksi khusus terhadap layar saat ini.
- `Ctrl+Alt+S` — Buka jendela Settings (toggle notifikasi, model default, performa, keamanan, dan shortcut).
- `Ctrl+Alt+X` — Emergency Stop untuk membatalkan eksekusi aksi & pemantauan seketika.

## Setup & Menjalankan
1. Pastikan `agy` CLI sudah terpasang (`%LOCALAPPDATA%\agy\bin\agy.exe`). Jika belum login, jalankan `agy` sekali di terminal untuk login akun Google Antigravity.
2. Jalankan daemon di terminal:
   ```powershell
   # Sesuaikan partisi/lokasi folder clone pada perangkat Anda (default nama folder: Sylva)
   Set-Location "<PARTISI>:\Sylva"
   .\.venv\Scripts\python.exe -m sylva
   ```
   Atau jalankan di background tanpa jendela console lewat `run_sylva.vbs`.
