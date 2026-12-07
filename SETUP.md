# SYLVA — Setup & Installation Guide

Panduan instalasi **SYLVA** untuk Windows 10/11.  
Anda tidak perlu melakukan setup manual satu per satu — cukup arahkan AI coding agent Anda untuk membaca file ini.

> **Rekomendasi Agent:** Gunakan **Antigravity** (karena SYLVA terintegrasi langsung dengan `agy` CLI dan akun Antigravity lokal tanpa perlu `GEMINI_API_KEY`), atau gunakan coding agent lain yang memiliki akses terminal Windows.

---

## Prompt Siap Pakai untuk AI Agent

Setelah meng-clone repository ini dan membukanya di workspace agent (direkomendasikan **Antigravity**), kirim prompt berikut:

```text
Baca SETUP.md di root repository ini, lalu lakukan seluruh langkah setup SYLVA pada perangkat Windows ini sampai virtual environment terpasang, seluruh unit test lulus, dan SYLVA siap dijalankan.
```

---

## Instruksi Teknis untuk Agent (Step-by-Step)

### 1. Verifikasi Environment
- **OS:** Windows 10 / 11 (x86_64). Aplikasi ini bergantung pada Win32 API (`RegisterHotKey`, `uiautomation`, `windows-toasts`, `winreg`).
- **Python:** Pastikan Python `>= 3.12` tersedia (`python --version` atau `py -3.12 --version`).

### 2. Pastikan Antigravity CLI (`agy`) Terpasang & Login (Default Provider)
Secara default (`"ai_provider": "agy_cli"` di `config.json`), SYLVA menggunakan `agy acp --stdio` sehingga **tidak membutuhkan `GEMINI_API_KEY`**.
1. Cek apakah `agy` sudah terpasang:
   ```powershell
   Get-Command agy -ErrorAction SilentlyContinue
   Test-Path "$env:LOCALAPPDATA\agy\bin\agy.exe"
   ```
2. Jika belum terpasang, pasang melalui PowerShell:
   ```powershell
   irm https://antigravity.google/cli/install.ps1 | iex
   ```
3. Pastikan user sudah login ke akun Google Antigravity pada `agy`. Jika belum, minta user menjalankan `agy` sekali di terminal untuk menyelesaikan login.
4. *(Opsional)* Jika ingin memakai Gemini API langsung sebagai pengganti/fallback `agy_cli`, salin `.env.example` menjadi `.env`, isi `GEMINI_API_KEY`, dan atur `SYLVA_AI_PROVIDER=gemini` (atau `"enable_fallback": true` di `config.json`).

### 3. Buat Virtual Environment & Install Dependensi
Jalankan dari root folder repository (default nama folder `Sylva` di partisi/lokasi pilihan Anda):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### 4. Verifikasi dengan Test Suite
Jalankan seluruh automated test dalam mode offscreen:

```powershell
$env:QT_QPA_PLATFORM="offscreen"
.\.venv\Scripts\python.exe -m pytest tests -v
```
Pastikan seluruh test lulus (`exit code 0`).

### 5. Menjalankan SYLVA
- **Dengan console (untuk cek log):**
  ```powershell
  .\.venv\Scripts\python.exe -m sylva
  ```
- **Di background tanpa jendela console:**
  Jalankan `SYLVA.exe` (double-click; launcher ringan pengganti VBS yang menjalankan `.venv\Scripts\pythonw.exe -m sylva`). Jika ingin build ulang `SYLVA.exe` dan icon `.ico`:
  ```powershell
  powershell -ExecutionPolicy Bypass -File .\tools\build_exe.ps1
  ```
- **Autostart saat login Windows:**
  Klik kanan ikon **SYLVA** di System Tray -> centang **Autostart on Windows Login** (atau aktifkan lewat Settings `Ctrl+Alt+S`).

---

## Shortcut Default

| Shortcut | Fungsi |
| :--- | :--- |
| `Ctrl+Shift+Space` | Tangkap monitor aktif & analisis layar otomatis |
| `Ctrl+Alt+P` | Buka Quick Prompt Bar |
| `Ctrl+Alt+D` | Buka / sembunyikan Quick Chat melayang (mendukung paste gambar clipboard & collapse) |
| `Ctrl+Alt+S` | Buka Settings |
| `Ctrl+Alt+M` | Ganti mode operasi (saat ini dikunci di `Read-Only`) |
| `Ctrl+Alt+X` | Emergency Stop |
