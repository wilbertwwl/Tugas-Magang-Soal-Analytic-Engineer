# Analisis Potensi Ekspor Indonesia

## Menjalankan
    python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    cp .env.example .env          
    docker compose up -d          
    python -m src.acquire         
    python -m src.export

## Perilaku akuisisi
- **Anti-duplikasi:** unique key (reporter, partner, hs_code, year, trade_flow, source) + upsert.
- **Resume:** jalankan ulang; slice berstatus `success` dilewati, `failed`/`empty` diambil lagi.
- **Pembaruan data:** `--refresh` mengambil ulang semua.
- **Kegagalan:** retry dengan backoff untuk 429/5xx/timeout; slice lain tetap diproses.
- **Log:** tabel `acquisition_log` dan `logs/acquisition.log`.
- **Data mentah:** respons API disimpan di `data/raw/`.

## Komoditas
View `v_common_hs` berisi HS4 yang pernah diekspor ke kelima negara selama periode.
Kelengkapan per tahun dinilai terpisah pada tahap analisis.

## Keterbatasan
- `--refresh` memperbarui dan menambah baris, tidak menghapus baris yang sudah hilang di sumber.
- Data kosong dapat berarti belum dilaporkan, bukan bernilai nol.

## Link Deploy
- https://analysis-ekspor.streamlit.app/
