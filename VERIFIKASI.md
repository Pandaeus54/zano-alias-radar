# VERIFIKASI: Zano Alias Radar v0.1.0

Tanggal: 7 Desember 2026 (build + verifikasi live di hari yang sama).
Workdir: `~/workspace/zano-quest/zano-alias-radar/`.
Semua angka di bawah ini berasal dari run nyata, bukan dari spike.
Spike (GO-CONDITIONAL) ada di
`~/workspace/zano-quest/alias-radar-spike/SPIKE-RESULT.md`.

## 1. Unit test: 58/58 lulus

```sh
PYTHONPATH=src python3 -m unittest tests.test_alias_radar
# Ran 58 tests in 0.658s - OK
```

Cakupan: fetch (parse record 9 field, X-Total-Count, search kosong,
exact-match vs substring, filter premium, retry setelah IncompleteRead,
fallback HTML __NEXT_DATA__, offset lewat total, get_info, health
check ok/degraded), score (panjang termasuk 255 valid dan <6 premium,
charset huruf besar ditolak, junk pattern, Levenshtein near-miss,
kata kamus, merek kurasi, batas skor 0-100), snapshot/diff
(new/changed/removed, deteksi perubahan address/komentar, id tidak
dipakai sebagai urutan, retry round, gagal jujur setelah semua round,
baseline tunggal), report (tanpa snapshot menolak, kotak search ada,
snapshot ter-embed, escape HTML), CLI (check TAKEN/AVAILABLE/invalid/
API mati, new baseline, history/report tanpa data).

## 2. Verifikasi live ronde 1: `check`

Jalankan 7 Des 2026 ~16:57 WIB (09:57 UTC), dari workdir, tanpa
snapshot lokal, langsung ke API live.

| Perintah | Hasil |
|---|---|
| `alias check aaron` | TAKEN. Registered to `ZxBwBLbKRTLSZgkc4ZYmSbfuYbUbCrJVTeMeCSZwfd8z2dQaEFcQRsG93g1Ux53AnjSD1KZ5PhQ7s2QxbZYopAQY3BT3S73pv`, matrix True. Score 60/100 (length 30, word 0, junk 20, confusable 0, brand 10). Closest: `aaron` (distance 0). Near-matches: `aaronday`, `aaronrday`. Search matches: 3 total. Peringatan premium (<6 karakter) tampil. Exit 0. |
| `alias check valkyraqx7znonexistent` | AVAILABLE. Score 53/100 (length 8, word 0, junk 20, confusable 15, brand 10). Search matches: 0 total. Exit 0. |
| `alias check aaron@x` | ERROR: invalid characters: @ (allowed: a-z, 0-9, dot, hyphen). Exit 1. |

Catatan: alamat `aaron` di run live (`ZxBwBLbK...`) berbeda dari
fixture di test (yang berasal dari record lain di spike). Fixture
hanya menguji bentuk record, bukan isi spesifik alias.

## 3. Verifikasi live ronde 2: `snapshot` (penuh)

Tiga kali percobaan; dua gagal, satu berhasil. Ketiganya dicatat
di sini karena kegagalannya yang memaksa perbaikan desain.

### Percobaan 1 (gagal, jujur)

Run 7 Des 09:57-10:02 UTC, 343 detik, 8 worker, retry 5.
Satu page (offset 320) gagal setelah 5 retry:
`Remote end closed connection without response`. Tool menolak
menyimpan snapshot parsial: `DEGRADED ... No snapshot was saved.`
Exit 1. Perilaku ini benar sesuai spesifikasi.

### Percobaan 2 (gagal, terbunuh dari luar)

Run ulang dengan retry 8, dijalankan sebagai background exec,
terbunuh SIGTERM pada ~228 detik (10:03-10:07 UTC). Penyebab
SIGTERM tidak diketahui; prosesnya sehat saat terbunuh (tidak ada
error di log). Bukan defect tool. Tidak ada snapshot tersimpan.

### Perbaikan dari dua kegagalan itu

- Retry per page 5 menjadi 8, backoff diperpanjang sampai 16 detik
  (jendela total sekitar 31 detik).
- Snapshot memakai retry round: offset yang gagal di satu round
  dicoba lagi di round berikutnya, sampai 4 round dengan jeda 20
  detik antar round, sebelum menyerah jujur. Alasannya: transport
  egress VM gagal dalam jendela berkorelasi yang lebih panjang
  dari budget retry satu page (offset 320 gagal 5x lalu menjawab
  normal beberapa menit kemudian, dibuktikan lewat curl dan urllib).
- Worker 8 menjadi 4 untuk mengurangi tekanan koneksi paralel.
- Estimasi waktu snapshot 2-4 menit dikoreksi menjadi 10-15 menit
  (run pertama yang sukses memakan 722,9 detik).
- Dua unit test baru menutup perilaku ini (retry round memulihkan
  page yang gagal sekali; gagal persisten menyerah jujur dengan
  menyebut offset).

### Percobaan 3 (berhasil)

Run 7 Des 10:15-10:27 UTC (nohup, output unbuffered), selesai
dengan `snapshot saved: 16594 aliases (38 premium) at
2026-12-07T10:27:20.165146Z, took 722.9s`. Baseline pertama; feed
baru tersedia setelah snapshot berikutnya.

Pemeriksaan silang terhadap `get_aliases_count` live di jam yang
sama: `{"aliasesAmount":16594,"premiumAliasesAmount":38}`.
Snapshot cocok persis: 16.594 record, 16.594 alias unik, 38
premium, 635 terhubung Matrix, 9.609 berkomentar, 88 pola junk,
2 alias 255 karakter (cocok dengan temuan spike).

`alias history` menampilkan 1 entri dengan angka yang sama.
`alias new` menjawab jujur baseline: "Baseline made today; the
new-alias feed is available after the next snapshot." Exit 0.

## 4. Verifikasi live ronde 3: `report`

`alias report` 7 Des 10:29 UTC: `report written:
data/report.html`, 3.350.692 byte, snapshot 16.594 alias per
2026-12-07T10:27:20Z. Exit 0.

Pemeriksaan isi file:

- Kotak search (`id="q"`) ada; snapshot ter-embed sebagai JSON
  (16.594 record, total cocok); 652 kata wordlist ter-embed.
- "Premium aliases (all 38, under 6 characters)" ada.
- Leaderboard Shortest / Dictionary-word / Numeric / Junk ada.
- Kalimat jujur ada: "first seen in a snapshot", "undocumented",
  estimasi biaya "0.1 ZANO".

Uji ujung-ke-ujung search client-side (Node, DOM distub, 7 Des
10:29 UTC): `aaron` menghasilkan TAKEN, Score 60/100 dengan
breakdown yang sama persis dengan CLI, near-match `aaronday`,
`aaronrday`, plus peringatan premium. `valkyraqx7znonexistent`
menghasilkan AVAILABLE, Score 53/100, sama dengan CLI.
`Aaron@x` menghasilkan Invalid (karakter @).

Satu perbedaan yang disengaja, dicatat di sini: kotak search di
report mengubah input menjadi huruf kecil dulu lalu memeriksa
bentuk itu (jadi "Aaron" memeriksa "aaron"), sementara CLI `check`
menolak huruf besar sebagai error mengikuti aturan core. Keduanya
jujur; report memilih normalisasi, CLI memilih strict.

## 5. Perbaikan lain yang ditemukan saat verifikasi

- `default_wordlist_path()` menghitung repo root tiga level di
  atas package (jatuh di `zano-quest/`), sehingga wordlist tidak
  ditemukan dan skor kata selalu 0. Diperbaiki: loader mencoba
  `./wordlist.txt`, repo root, lalu direktori package (plus
  `wordlist.txt` disalin ke dalam package dan didaftarkan sebagai
  package-data supaya install pip tetap menemukannya).
- Report menyisipkan snapshot JSON mentah ke dalam blok `<script>`:
  komentar berisi `</script>` akan menutup tag script. Diperbaiki:
  `</` di-escape menjadi `<\/` di JSON yang di-embed (escape JSON
  yang valid). Daftar alias juga sempat double-escape komentar
  (`&amp;lt;`); diperbaiki menjadi escape sekali.
- `http_get` tidak menangkap `http.client.IncompleteRead`
  (bukan subclass OSError), padahal itu mode gagal live dari VM
  ini. Diperbaiki: tangkap `http.client.HTTPException`.

## 6. File

- `src/zano_alias_radar/fetch.py` - klien API explorer (page 20,
  retry 8, fallback HTML)
- `src/zano_alias_radar/score.py` - validasi aturan core + scoring
- `src/zano_alias_radar/snapshot.py` - snapshot penuh, diff, history
- `src/zano_alias_radar/report.py` - laporan HTML statis
- `src/zano_alias_radar/cli.py` - perintah check/new/snapshot/
  history/report
- `wordlist.txt` - 652 kata kurasi (juga di dalam package)
- `data/snapshot.json` - snapshot penuh 7 Des 10:27 UTC (16.594)
- `data/history.jsonl` - 1 entri (baseline)
- `data/report.html` - laporan statis (3.350.692 byte)
- `tests/test_alias_radar.py` - 58 unit test
- `README.md`, `CHANGELOG.md`, `LICENSE` (MIT, SPDX literal),
  `pyproject.toml`

## 7. Yang TIDAK dilakukan

Tidak ada publish ke GitHub, tidak ada submit ke Quest. Keduanya
menunggu tap pandaeus terpisah. Tidak ada wallet, sign-in,
registrasi alias, atau pembelian dalam pekerjaan ini.
