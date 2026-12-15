"""
AKP-HEIMA-BETON - Database Migration Engine
Menangani penambahan kolom, tabel, index, dan sinkronisasi data transisi tanpa merusak data lama.
"""

import hashlib
import secrets
from typing import List, Callable, Optional


def run_schema_migration(conn, on_recalculate_kas: Optional[Callable] = None):
    """Menambahkan kolom dan tabel baru ke database yang sudah ada tanpa menghapus data lama"""
    cursor = conn.cursor()

    # Helper untuk cek keberadaan kolom
    def get_column_names(table_name: str) -> List[str]:
        cursor.execute(f"PRAGMA table_info({table_name})")
        return [row[1] for row in cursor.fetchall()]

    # 1. Migrasi Material
    mat_cols = get_column_names("material")
    if "harga_beli_terbaru" not in mat_cols:
        cursor.execute("ALTER TABLE material ADD COLUMN harga_beli_terbaru REAL DEFAULT 0")

    # 2. Migrasi Mutu Beton
    mutu_cols = get_column_names("mutu_beton")
    if "harga_jual_per_m3" not in mutu_cols:
        cursor.execute("ALTER TABLE mutu_beton ADD COLUMN harga_jual_per_m3 REAL DEFAULT 0")
    if "biaya_operasional_per_m3" not in mutu_cols:
        cursor.execute("ALTER TABLE mutu_beton ADD COLUMN biaya_operasional_per_m3 REAL DEFAULT 0")

    # 3. Migrasi Stok Masuk
    stok_cols = get_column_names("stok_masuk")
    if "harga_satuan" not in stok_cols:
        cursor.execute("ALTER TABLE stok_masuk ADD COLUMN harga_satuan REAL DEFAULT 0")
    if "total_biaya" not in stok_cols:
        cursor.execute("ALTER TABLE stok_masuk ADD COLUMN total_biaya REAL DEFAULT 0")
    if "pembayaran_semen_id" not in stok_cols:
        cursor.execute("ALTER TABLE stok_masuk ADD COLUMN pembayaran_semen_id INTEGER")

    # 4. Migrasi Pengiriman
    pengiriman_cols = get_column_names("pengiriman")
    if "hpp_per_m3" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN hpp_per_m3 REAL DEFAULT 0")
    if "total_hpp" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN total_hpp REAL DEFAULT 0")
    if "harga_jual_per_m3" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN harga_jual_per_m3 REAL DEFAULT 0")
    if "total_pendapatan" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN total_pendapatan REAL DEFAULT 0")
    if "margin_laba_rp" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN margin_laba_rp REAL DEFAULT 0")
    if "margin_laba_persen" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN margin_laba_persen REAL DEFAULT 0")
    if "hide_harga_sj" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN hide_harga_sj INTEGER DEFAULT 0")
    if "status_bbm" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN status_bbm TEXT DEFAULT 'Belum Diisi'")
    if "solar_liter" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN solar_liter REAL DEFAULT 0")

    # 5. Migrasi Pembayaran Semen & Material
    semen_cols = get_column_names("pembayaran_semen")
    if "stok_masuk_id" not in semen_cols:
        cursor.execute("ALTER TABLE pembayaran_semen ADD COLUMN stok_masuk_id INTEGER")
    if "supplier" not in semen_cols:
        cursor.execute("ALTER TABLE pembayaran_semen ADD COLUMN supplier TEXT")
    if "kategori_piutang" not in semen_cols:
        cursor.execute("ALTER TABLE pembayaran_semen ADD COLUMN kategori_piutang TEXT DEFAULT 'kantor'")
    if "material_id" not in semen_cols:
        cursor.execute("ALTER TABLE pembayaran_semen ADD COLUMN material_id INTEGER")
    if "jatuh_tempo" not in semen_cols:
        cursor.execute("ALTER TABLE pembayaran_semen ADD COLUMN jatuh_tempo TEXT")

    stok_cols = get_column_names("stok_masuk")
    if "kategori_piutang" not in stok_cols:
        cursor.execute("ALTER TABLE stok_masuk ADD COLUMN kategori_piutang TEXT DEFAULT 'kantor'")
    if "jatuh_tempo" not in stok_cols:
        cursor.execute("ALTER TABLE stok_masuk ADD COLUMN jatuh_tempo TEXT")
    if "tanggal_datang" not in stok_cols:
        cursor.execute("ALTER TABLE stok_masuk ADD COLUMN tanggal_datang TEXT")
        cursor.execute("""
            UPDATE stok_masuk 
            SET tanggal_datang = (SELECT tanggal_datang FROM pembayaran_semen WHERE pembayaran_semen.id = stok_masuk.pembayaran_semen_id)
            WHERE tanggal_datang IS NULL AND pembayaran_semen_id IS NOT NULL
        """)

    # 6. Migrasi Saldo Kas
    kas_cols = get_column_names("saldo_kas")
    if "referensi_tipe" not in kas_cols:
        cursor.execute("ALTER TABLE saldo_kas ADD COLUMN referensi_tipe TEXT")
    if "referensi_id" not in kas_cols:
        cursor.execute("ALTER TABLE saldo_kas ADD COLUMN referensi_id INTEGER")
    if "is_hidden" not in kas_cols:
        cursor.execute("ALTER TABLE saldo_kas ADD COLUMN is_hidden INTEGER DEFAULT 0")

    # 11. Migrasi Tipe Proyek (Proyek Dalam / Proyek Luar)
    proyek_cols = get_column_names("proyek")
    if "tipe_proyek" not in proyek_cols:
        cursor.execute("ALTER TABLE proyek ADD COLUMN tipe_proyek TEXT DEFAULT 'luar'")

    # 12. Migrasi Tabel Kendaraan & Armada Operasional
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS kendaraan (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        no_plat TEXT UNIQUE NOT NULL,
        nama_kendaraan TEXT,
        jenis_kendaraan TEXT NOT NULL DEFAULT 'Truk Mixer',
        kapasitas_m3 REAL DEFAULT 0,
        driver_default TEXT,
        status TEXT DEFAULT 'tersedia',
        keterangan_operasional TEXT,
        catatan TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kendaraan_plat ON kendaraan(no_plat)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kendaraan_status ON kendaraan(status)")

    # 13. Migrasi Kolom kendaraan_id, driver, proyek_id, jenis_transaksi, is_hidden di kas_kantor
    kas_kantor_cols = get_column_names("kas_kantor")
    if "kendaraan_id" not in kas_kantor_cols:
        cursor.execute("ALTER TABLE kas_kantor ADD COLUMN kendaraan_id INTEGER REFERENCES kendaraan(id)")
    if "driver" not in kas_kantor_cols:
        cursor.execute("ALTER TABLE kas_kantor ADD COLUMN driver TEXT")
    if "proyek_id" not in kas_kantor_cols:
        cursor.execute("ALTER TABLE kas_kantor ADD COLUMN proyek_id INTEGER REFERENCES proyek(id)")
    if "pengiriman_id" not in kas_kantor_cols:
        cursor.execute("ALTER TABLE kas_kantor ADD COLUMN pengiriman_id INTEGER REFERENCES pengiriman(id)")
    if "jenis_transaksi" not in kas_kantor_cols:
        cursor.execute("ALTER TABLE kas_kantor ADD COLUMN jenis_transaksi TEXT DEFAULT 'Pengeluaran'")
        cursor.execute("UPDATE kas_kantor SET jenis_transaksi = 'Pengeluaran' WHERE jenis_transaksi IS NULL")
    if "is_hidden" not in kas_kantor_cols:
        cursor.execute("ALTER TABLE kas_kantor ADD COLUMN is_hidden INTEGER DEFAULT 0")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kas_kantor_kendaraan ON kas_kantor(kendaraan_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kas_kantor_proyek ON kas_kantor(proyek_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kas_kantor_pengiriman ON kas_kantor(pengiriman_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kas_kantor_jenis ON kas_kantor(jenis_transaksi)")

    # Bersihkan entri turunan kas_kantor di saldo_kas agar kas kantor berdiri sendiri
    cursor.execute("DELETE FROM saldo_kas WHERE referensi_tipe = 'kas_kantor'")

    # Backfill driver di data kas_kantor yang sudah ada dari kendaraan.driver_default jika masih kosong
    cursor.execute("""
    UPDATE kas_kantor 
    SET driver = (
        SELECT k.driver_default FROM kendaraan k WHERE k.id = kas_kantor.kendaraan_id LIMIT 1
    )
    WHERE (driver IS NULL OR TRIM(driver) = '') AND kendaraan_id IS NOT NULL
    """)

    # 14. Migrasi Kolom kendaraan_id di pengiriman
    pengiriman_cols = get_column_names("pengiriman")
    if "kendaraan_id" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN kendaraan_id INTEGER REFERENCES kendaraan(id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_pengiriman_kendaraan ON pengiriman(kendaraan_id)")

    # Performance Indexing untuk seluruh relasi & pencarian
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_saldo_kas_kat ON saldo_kas(kategori)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_saldo_kas_ref ON saldo_kas(referensi_tipe, referensi_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proyek_piutang_tgl ON proyek_piutang(tanggal)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proyek_bayar_tgl ON proyek_pembayaran(tanggal)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_pembayaran_semen_tgl ON pembayaran_semen(tanggal_datang)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_semen_cicilan_psid ON pembayaran_semen_cicilan(pembayaran_semen_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_resep_mutu ON mutu_beton_resep(mutu_beton_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_pengiriman_detail_pid ON pengiriman_detail(pengiriman_id)")

    # Backfill kendaraan_id di data pengiriman yang sudah ada berdasarkan no_plat_truk
    cursor.execute("""
    UPDATE pengiriman 
    SET kendaraan_id = (
        SELECT k.id FROM kendaraan k WHERE UPPER(k.no_plat) = UPPER(pengiriman.no_plat_truk) LIMIT 1
    )
    WHERE kendaraan_id IS NULL AND no_plat_truk IS NOT NULL AND TRIM(no_plat_truk) != ''
    """)

    # 7. Sinkronisasi Data Lama Tagihan Proyek ke Proyek Piutang & Pembayaran jika tabel baru masih kosong
    cursor.execute("SELECT COUNT(*) FROM proyek_piutang")
    if cursor.fetchone()[0] == 0:
        cursor.execute("SELECT COUNT(*) FROM tagihan_proyek")
        if cursor.fetchone()[0] > 0:
            cursor.execute("SELECT * FROM tagihan_proyek ORDER BY tanggal ASC, id ASC")
            old_tags = cursor.fetchall()
            for row in old_tags:
                p_id = row["proyek_id"]
                tgl = row["tanggal"]
                t_masuk = float(row["tagihan_masuk"] or 0)
                p_bayar = float(row["pembayaran_material"] or 0)
                ket = row["keterangan"] or ""

                if t_masuk > 0:
                    cursor.execute("""
                    INSERT INTO proyek_piutang (proyek_id, tanggal, total_tagihan, keterangan)
                    VALUES (?, ?, ?, ?)
                    """, (p_id, tgl, t_masuk, ket if ket else "Tagihan Proyek (Migrasi)"))
                if p_bayar > 0:
                    cursor.execute("""
                    INSERT INTO proyek_pembayaran (proyek_id, tanggal, nominal, keterangan)
                    VALUES (?, ?, ?, ?)
                    """, (p_id, tgl, p_bayar, ket if ket else "Pembayaran Proyek (Migrasi)"))

    # 8. Sinkronisasi Pengiriman Lama yang belum ada HPP / Harga Jual
    cursor.execute("SELECT id, mutu_beton_id, volume_m3, proyek_id, tanggal FROM pengiriman WHERE total_pendapatan = 0 OR total_pendapatan IS NULL")
    old_shipments = cursor.fetchall()
    for sh in old_shipments:
        p_id = sh["id"]
        m_id = sh["mutu_beton_id"]
        vol = float(sh["volume_m3"] or 1.0)
        pr_id = sh["proyek_id"]
        tgl = sh["tanggal"]

        cursor.execute("SELECT kode, harga_jual_per_m3, biaya_operasional_per_m3 FROM mutu_beton WHERE id = ?", (m_id,))
        m_row = cursor.fetchone()
        if m_row:
            h_jual = float(m_row["harga_jual_per_m3"]) if m_row["harga_jual_per_m3"] is not None else 850000.0
            b_ops = float(m_row["biaya_operasional_per_m3"]) if m_row["biaya_operasional_per_m3"] is not None else 0.0
            
            # Hitung HPP dari resep
            cursor.execute("""
            SELECT r.jumlah_per_m3, m.harga_beli_terbaru
            FROM mutu_beton_resep r
            JOIN material m ON r.material_id = m.id
            WHERE r.mutu_beton_id = ?
            """, (m_id,))
            resep_rows = cursor.fetchall()
            hpp_unit = b_ops
            for rr in resep_rows:
                hpp_unit += (float(rr["jumlah_per_m3"] or 0) * float(rr["harga_beli_terbaru"] or 0))
            if hpp_unit <= b_ops:
                hpp_unit = 700000.0 # Fallback wajar jika harga material belum terset

            tot_hpp = hpp_unit * vol
            tot_pendapatan = h_jual * vol
            laba_rp = tot_pendapatan - tot_hpp
            laba_pct = (laba_rp / tot_pendapatan * 100.0) if tot_pendapatan > 0 else 0.0

            cursor.execute("""
            UPDATE pengiriman 
            SET hpp_per_m3 = ?, total_hpp = ?, harga_jual_per_m3 = ?, total_pendapatan = ?, margin_laba_rp = ?, margin_laba_persen = ?
            WHERE id = ?
            """, (hpp_unit, tot_hpp, h_jual, tot_pendapatan, laba_rp, laba_pct, p_id))

            # Buat entri piutang jika belum ada
            cursor.execute("SELECT COUNT(*) FROM proyek_piutang WHERE pengiriman_id = ?", (p_id,))
            if cursor.fetchone()[0] == 0:
                cursor.execute("""
                INSERT INTO proyek_piutang (proyek_id, pengiriman_id, tanggal, mutu_beton_kode, volume_m3, harga_satuan_m3, total_tagihan, keterangan)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (pr_id, p_id, tgl, m_row["kode"], vol, h_jual, tot_pendapatan, f"Pengiriman Beton {m_row['kode']} ({vol} m³)"))

    # 9. Migrasi Tabel Users & Inisialisasi Akun Admin
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        nama_lengkap TEXT NOT NULL,
        is_active INTEGER DEFAULT 1,
        last_login TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_users_username ON users(username)")
    
    # Pastikan default user admin dibuat jika tabel masih kosong
    cursor.execute("SELECT COUNT(*) FROM users")
    if cursor.fetchone()[0] == 0:
        salt = secrets.token_hex(16)
        pwd_hash = hashlib.pbkdf2_hmac('sha256', 'admin123'.encode('utf-8'), salt.encode('utf-8'), 100000).hex()
        stored_hash = f"{salt}${pwd_hash}"
        cursor.execute("""
        INSERT INTO users (username, password_hash, nama_lengkap, is_active)
        VALUES (?, ?, ?, 1)
        """, ('admin', stored_hash, 'Administrator AKP'))

    # Migrasi kolom role di tabel users jika belum ada
    cursor.execute("PRAGMA table_info(users)")
    u_cols = [col[1] for col in cursor.fetchall()]
    if "role" not in u_cols:
        cursor.execute("ALTER TABLE users ADD COLUMN role TEXT DEFAULT 'Operator'")
        cursor.execute("UPDATE users SET role = 'Administrator' WHERE username = 'admin'")

    # 10. Migrasi Tabel Individual Stok Per User
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_material_stok (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        material_id INTEGER NOT NULL,
        stok_saat_ini REAL DEFAULT 0,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
        FOREIGN KEY (material_id) REFERENCES material(id) ON DELETE CASCADE,
        UNIQUE (user_id, material_id)
    )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ums_user ON user_material_stok(user_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ums_material ON user_material_stok(material_id)")

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS user_stok_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        material_id INTEGER NOT NULL,
        tipe TEXT NOT NULL,
        jumlah REAL NOT NULL,
        referensi_id INTEGER,
        keterangan TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_usl_user ON user_stok_log(user_id)")

    # Inisialisasi user_material_stok untuk semua user & material yang sudah ada
    cursor.execute("SELECT id FROM users WHERE is_active = 1")
    all_users = cursor.fetchall()
    cursor.execute("SELECT id, stok_saat_ini FROM material")
    all_mats = cursor.fetchall()
    for u in all_users:
        for m in all_mats:
            cursor.execute("""
            INSERT OR IGNORE INTO user_material_stok (user_id, material_id, stok_saat_ini)
            VALUES (?, ?, ?)
            """, (u["id"], m["id"], float(m["stok_saat_ini"] or 0)))

    # 15. Migrasi Tabel Material Pembuangan (Waste / Kerusakan / Afkir)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS material_pembuangan (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        material_id INTEGER NOT NULL,
        tanggal TEXT NOT NULL,
        jumlah REAL NOT NULL,
        satuan TEXT,
        alasan TEXT,
        petugas TEXT,
        user_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (material_id) REFERENCES material(id) ON DELETE CASCADE,
        FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL
    )
    """)

    # 16. Migrasi Tabel Invoice & Relasi ke Pengiriman & Piutang
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS invoice (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        no_invoice TEXT UNIQUE NOT NULL,
        tanggal TEXT NOT NULL,
        proyek_id INTEGER NOT NULL REFERENCES proyek(id) ON DELETE RESTRICT,
        mutu_beton_id INTEGER NOT NULL REFERENCES mutu_beton(id) ON DELETE RESTRICT,
        volume_total REAL NOT NULL,
        volume_terkirim REAL DEFAULT 0,
        sisa_volume REAL NOT NULL,
        harga_per_m3 REAL NOT NULL,
        total_nilai REAL NOT NULL,
        status TEXT DEFAULT 'Berjalan',
        keterangan TEXT,
        piutang_id INTEGER REFERENCES proyek_piutang(id) ON DELETE SET NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_invoice_proyek ON invoice(proyek_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_invoice_status ON invoice(status)")

    pengiriman_cols = get_column_names("pengiriman")
    if "invoice_id" not in pengiriman_cols:
        cursor.execute("ALTER TABLE pengiriman ADD COLUMN invoice_id INTEGER REFERENCES invoice(id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_pengiriman_inv ON pengiriman(invoice_id)")

    piutang_cols = get_column_names("proyek_piutang")
    if "invoice_id" not in piutang_cols:
        cursor.execute("ALTER TABLE proyek_piutang ADD COLUMN invoice_id INTEGER REFERENCES invoice(id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_piutang_inv ON proyek_piutang(invoice_id)")

    if on_recalculate_kas:
        on_recalculate_kas(cursor)
    conn.commit()
