"""
AKP-HEIMA-BETON - Database Schema Definition
Definisi DDL tabel dan index SQLite resmi untuk batching plant.
"""

def create_all_tables(cursor):
    """Membuat seluruh tabel dan indeks aplikasi jika belum ada"""
    
    # 0. Tabel Invoice (Kontrak Pemesanan & Target Volume Beton)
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
    
    # 1. Tabel Material
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS material (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kode TEXT UNIQUE,
        nama TEXT NOT NULL,
        satuan TEXT NOT NULL,
        stok_saat_ini REAL DEFAULT 0,
        stok_minimum REAL DEFAULT 0,
        harga_beli_terbaru REAL DEFAULT 0,
        keterangan TEXT
    )
    """)

    # 2. Tabel Histori Harga Beli Material
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS material_harga_histori (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        material_id INTEGER NOT NULL,
        tanggal TEXT NOT NULL,
        harga_beli REAL NOT NULL,
        keterangan TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (material_id) REFERENCES material(id) ON DELETE CASCADE
    )
    """)

    # 2b. Tabel Pembuangan Material (Waste)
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
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_mat_pembuangan_mat ON material_pembuangan(material_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_mat_pembuangan_tgl ON material_pembuangan(tanggal)")

    # 3. Tabel Proyek
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS proyek (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        nama TEXT NOT NULL UNIQUE,
        lokasi TEXT,
        status TEXT DEFAULT 'aktif', -- 'aktif' atau 'selesai'
        keterangan TEXT
    )
    """)

    # 4. Tabel Mutu Beton
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS mutu_beton (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kode TEXT NOT NULL UNIQUE,
        nama TEXT,
        harga_jual_per_m3 REAL DEFAULT 0,
        biaya_operasional_per_m3 REAL DEFAULT 0,
        keterangan TEXT
    )
    """)

    # 5. Tabel Resep Mutu Beton (Many-to-Many: Mutu Beton x Material)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS mutu_beton_resep (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        mutu_beton_id INTEGER NOT NULL,
        material_id INTEGER NOT NULL,
        jumlah_per_m3 REAL NOT NULL,
        FOREIGN KEY (mutu_beton_id) REFERENCES mutu_beton(id) ON DELETE CASCADE,
        FOREIGN KEY (material_id) REFERENCES material(id) ON DELETE RESTRICT,
        UNIQUE (mutu_beton_id, material_id)
    )
    """)

    # 6. Tabel Pembayaran / Hutang Semen Supplier
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS pembayaran_semen (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        stok_masuk_id INTEGER,
        no_order TEXT,
        supplier TEXT,
        tanggal_order TEXT,
        tanggal_datang TEXT,
        jatuh_tempo TEXT,
        jumlah_ton REAL NOT NULL,
        harga_per_ton REAL NOT NULL,
        total_harga REAL NOT NULL,
        keterangan TEXT,
        kategori_piutang TEXT DEFAULT 'kantor',
        material_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # 7. Tabel Cicilan / Pembayaran Semen ke Supplier
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS pembayaran_semen_cicilan (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        pembayaran_semen_id INTEGER,
        tanggal TEXT NOT NULL,
        nominal REAL NOT NULL,
        metode TEXT DEFAULT 'Transfer',
        keterangan TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (pembayaran_semen_id) REFERENCES pembayaran_semen(id) ON DELETE SET NULL
    )
    """)

    # 8. Tabel Stok Masuk
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS stok_masuk (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        material_id INTEGER NOT NULL,
        tanggal TEXT NOT NULL,
        jumlah REAL NOT NULL,
        no_plat TEXT,
        supplier TEXT,
        harga_satuan REAL DEFAULT 0,
        total_biaya REAL DEFAULT 0,
        pembayaran_semen_id INTEGER,
        keterangan TEXT,
        kategori_piutang TEXT DEFAULT 'kantor',
        jatuh_tempo TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (material_id) REFERENCES material(id) ON DELETE RESTRICT,
        FOREIGN KEY (pembayaran_semen_id) REFERENCES pembayaran_semen(id) ON DELETE SET NULL
    )
    """)

    # 9. Tabel Pengiriman (Produksi & Delivery)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS pengiriman (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        no_surat_jalan TEXT,
        tanggal TEXT NOT NULL,
        mutu_beton_id INTEGER NOT NULL,
        volume_m3 REAL NOT NULL,
        proyek_id INTEGER NOT NULL,
        tujuan_pengiriman TEXT,
        no_plat_truk TEXT,
        driver TEXT,
        hpp_per_m3 REAL DEFAULT 0,
        total_hpp REAL DEFAULT 0,
        harga_jual_per_m3 REAL DEFAULT 0,
        total_pendapatan REAL DEFAULT 0,
        margin_laba_rp REAL DEFAULT 0,
        margin_laba_persen REAL DEFAULT 0,
        catatan TEXT,
        hide_harga_sj INTEGER DEFAULT 0,
        kendaraan_id INTEGER,
        solar_liter REAL DEFAULT 0,
        status_bbm TEXT DEFAULT 'Belum Diisi',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (mutu_beton_id) REFERENCES mutu_beton(id) ON DELETE RESTRICT,
        FOREIGN KEY (proyek_id) REFERENCES proyek(id) ON DELETE RESTRICT,
        FOREIGN KEY (kendaraan_id) REFERENCES kendaraan(id) ON DELETE SET NULL
    )
    """)

    # 10. Tabel Detail Pengiriman (Material terpakai dari Resep x Volume)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS pengiriman_detail (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        pengiriman_id INTEGER NOT NULL,
        material_id INTEGER NOT NULL,
        jumlah_terpakai REAL NOT NULL,
        FOREIGN KEY (pengiriman_id) REFERENCES pengiriman(id) ON DELETE CASCADE,
        FOREIGN KEY (material_id) REFERENCES material(id) ON DELETE RESTRICT
    )
    """)

    # 11. Tabel Tagihan / Piutang Proyek Terintegrasi
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS proyek_piutang (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyek_id INTEGER NOT NULL,
        pengiriman_id INTEGER,
        tanggal TEXT NOT NULL,
        no_surat_jalan TEXT,
        mutu_beton_kode TEXT,
        volume_m3 REAL DEFAULT 0,
        harga_satuan_m3 REAL DEFAULT 0,
        total_tagihan REAL NOT NULL,
        keterangan TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (proyek_id) REFERENCES proyek(id) ON DELETE CASCADE,
        FOREIGN KEY (pengiriman_id) REFERENCES pengiriman(id) ON DELETE SET NULL
    )
    """)

    # 12. Tabel Pembayaran / Termin Masuk dari Proyek Klien
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS proyek_pembayaran (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyek_id INTEGER NOT NULL,
        tanggal TEXT NOT NULL,
        nominal REAL NOT NULL,
        metode TEXT DEFAULT 'Transfer Bank',
        nomor_bukti TEXT,
        keterangan TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (proyek_id) REFERENCES proyek(id) ON DELETE CASCADE
    )
    """)

    # 13. Tabel Tagihan Proyek Lama (Backward compatibility)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS tagihan_proyek (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        proyek_id INTEGER NOT NULL,
        tanggal TEXT NOT NULL,
        tagihan_masuk REAL DEFAULT 0,
        pembayaran_material REAL DEFAULT 0,
        saldo_akhir REAL DEFAULT 0,
        keterangan TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (proyek_id) REFERENCES proyek(id) ON DELETE RESTRICT
    )
    """)

    # 14. Tabel Kas Kantor (Mutasi Kas Masuk / Modal & Pengeluaran Harian Non-Semen)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS kas_kantor (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tanggal TEXT NOT NULL,
        nomor_nota TEXT,
        kategori TEXT NOT NULL,
        nominal REAL NOT NULL,
        penerima_toko TEXT,
        keterangan TEXT,
        lampiran_foto TEXT,
        kendaraan_id INTEGER,
        proyek_id INTEGER,
        pengiriman_id INTEGER,
        jenis_transaksi TEXT DEFAULT 'Pengeluaran',
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (kendaraan_id) REFERENCES kendaraan(id) ON DELETE SET NULL,
        FOREIGN KEY (proyek_id) REFERENCES proyek(id) ON DELETE SET NULL,
        FOREIGN KEY (pengiriman_id) REFERENCES pengiriman(id) ON DELETE SET NULL
    )
    """)

    # 15. Tabel Gaji Karyawan
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS gaji_karyawan (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tanggal_bayar TEXT NOT NULL,
        periode_gaji TEXT NOT NULL,
        nama_karyawan TEXT NOT NULL,
        jabatan TEXT,
        nominal_gaji REAL NOT NULL,
        potongan_tunjangan REAL DEFAULT 0,
        total_dibayar REAL NOT NULL,
        metode_bayar TEXT DEFAULT 'Tunai',
        keterangan TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # 16. Tabel Saldo Kas Batching Plant Terpadu
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS saldo_kas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        tanggal TEXT NOT NULL,
        keterangan TEXT,
        saldo_masuk REAL DEFAULT 0,
        saldo_keluar REAL DEFAULT 0,
        total_saldo REAL DEFAULT 0,
        kategori TEXT DEFAULT 'Operasional',
        referensi_tipe TEXT,
        referensi_id INTEGER,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # 17. Tabel Pengaturan / Profil
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS pengaturan (
        kunci TEXT PRIMARY KEY,
        nilai TEXT
    )
    """)

    # 18. Tabel Individual Stok Per User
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

    # 19. Tabel Log Mutasi Stok Individual Per User (Audit Trail)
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

    # 20. Tabel Kendaraan & Armada Operasional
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

    # Indexing untuk kecepatan pencarian
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_pengiriman_tgl ON pengiriman(tanggal)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_pengiriman_proyek ON pengiriman(proyek_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_stok_masuk_tgl ON stok_masuk(tanggal)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_saldo_kas_tgl ON saldo_kas(tanggal)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proyek_piutang_pr ON proyek_piutang(proyek_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_proyek_bayar_pr ON proyek_pembayaran(proyek_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kas_kantor_tgl ON kas_kantor(tanggal)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_gaji_tgl ON gaji_karyawan(tanggal_bayar)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ums_user ON user_material_stok(user_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ums_material ON user_material_stok(material_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_usl_user ON user_stok_log(user_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kendaraan_plat ON kendaraan(no_plat)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_kendaraan_status ON kendaraan(status)")
