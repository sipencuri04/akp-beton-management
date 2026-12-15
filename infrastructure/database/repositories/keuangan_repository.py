from typing import List, Dict, Any, Optional
from datetime import datetime
from infrastructure.database.connection import get_connection


class KeuanganRepository:
    """Repository untuk seluruh entitas modul keuangan: hutang semen, piutang proyek, kas kantor, gaji, dan saldo kas"""

    # ==============================================================================
    # PILAR 1: KEUANGAN - HUTANG & PEMBAYARAN SEMEN SUPPLIER
    # ==============================================================================

    def get_pembayaran_semen_list(self, kategori_piutang: Optional[str] = None, search: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT 
                p.*,
                m.nama AS material_nama,
                m.kode AS material_kode,
                m.satuan AS material_satuan,
                COALESCE((SELECT SUM(c.nominal) FROM pembayaran_semen_cicilan c WHERE c.pembayaran_semen_id = p.id), 0) AS total_dibayar,
                (p.total_harga - COALESCE((SELECT SUM(c.nominal) FROM pembayaran_semen_cicilan c WHERE c.pembayaran_semen_id = p.id), 0)) AS sisa_hutang
            FROM pembayaran_semen p
            LEFT JOIN material m ON p.material_id = m.id
            WHERE 1=1
            """
            params = []
            if kategori_piutang and kategori_piutang.lower() in ("kantor", "perusahaan"):
                query += " AND LOWER(COALESCE(p.kategori_piutang, 'kantor')) = ?"
                params.append(kategori_piutang.lower())
            if search:
                query += " AND (p.no_order LIKE ? OR p.supplier LIKE ? OR p.keterangan LIKE ? OR m.nama LIKE ?)"
                s_term = f"%{search}%"
                params.extend([s_term, s_term, s_term, s_term])
            query += " ORDER BY p.tanggal_order DESC, p.id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_cicilan_semen_list(self, order_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT c.*, p.no_order, p.supplier, p.tanggal_order, p.jumlah_ton, p.kategori_piutang
            FROM pembayaran_semen_cicilan c
            LEFT JOIN pembayaran_semen p ON c.pembayaran_semen_id = p.id
            WHERE 1=1
            """
            params = []
            if order_id:
                query += " AND c.pembayaran_semen_id = ?"
                params.append(order_id)
            query += " ORDER BY c.tanggal DESC, c.id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_ringkasan_hutang_semen(self, kategori_piutang: Optional[str] = None) -> Dict[str, float]:
        with get_connection() as conn:
            cursor = conn.cursor()
            where_clause = ""
            params = []
            if kategori_piutang and kategori_piutang.lower() in ("kantor", "perusahaan"):
                where_clause = " WHERE LOWER(COALESCE(kategori_piutang, 'kantor')) = ?"
                params.append(kategori_piutang.lower())

            cursor.execute(f"SELECT COALESCE(SUM(total_harga), 0) FROM pembayaran_semen{where_clause}", params)
            total_tagihan = cursor.fetchone()[0]

            if kategori_piutang and kategori_piutang.lower() in ("kantor", "perusahaan"):
                cursor.execute("""
                SELECT COALESCE(SUM(c.nominal), 0) 
                FROM pembayaran_semen_cicilan c
                JOIN pembayaran_semen p ON c.pembayaran_semen_id = p.id
                WHERE LOWER(COALESCE(p.kategori_piutang, 'kantor')) = ?
                """, params)
            else:
                cursor.execute("SELECT COALESCE(SUM(nominal), 0) FROM pembayaran_semen_cicilan")
            total_dibayar = cursor.fetchone()[0]

            return {
                "total_tagihan_semen": float(total_tagihan or 0),
                "total_dibayar": float(total_dibayar or 0),
                "sisa_hutang_semen": float((total_tagihan or 0) - (total_dibayar or 0))
            }

    # ==============================================================================
    # PILAR 2: KEUANGAN - PIUTANG & PEMBAYARAN PROYEK KLIEN
    # ==============================================================================

    def get_proyek_piutang_list(self, proyek_id: Optional[int] = None, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT pi.*, p.nama AS proyek_nama, p.lokasi AS proyek_lokasi
            FROM proyek_piutang pi
            JOIN proyek p ON pi.proyek_id = p.id
            WHERE 1=1
            """
            params = []
            if proyek_id:
                query += " AND pi.proyek_id = ?"
                params.append(proyek_id)
            if start_date:
                query += " AND pi.tanggal >= ?"
                params.append(start_date)
            if end_date:
                query += " AND pi.tanggal <= ?"
                params.append(end_date)
                
            query += " ORDER BY pi.id DESC, pi.tanggal DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_proyek_pembayaran_list(self, proyek_id: Optional[int] = None, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT pb.*, p.nama AS proyek_nama, p.lokasi AS proyek_lokasi
            FROM proyek_pembayaran pb
            JOIN proyek p ON pb.proyek_id = p.id
            WHERE 1=1
            """
            params = []
            if proyek_id:
                query += " AND pb.proyek_id = ?"
                params.append(proyek_id)
            if start_date:
                query += " AND pb.tanggal >= ?"
                params.append(start_date)
            if end_date:
                query += " AND pb.tanggal <= ?"
                params.append(end_date)
                
            query += " ORDER BY pb.id DESC, pb.tanggal DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_rekap_saldo_per_proyek(self, tipe_proyek: Optional[str] = None) -> List[Dict[str, Any]]:
        """Rekapitulasi total tagihan, pembayaran masuk, sisa piutang, dan volume cor per proyek.
        Filter opsional: tipe_proyek = 'dalam' | 'luar' | None (semua).
        Diurutkan: Piutang baru/terkini selalu berada di nomor 1 (paling atas)."""
        with get_connection() as conn:
            cursor = conn.cursor()
            params = []
            where_clause = ""
            if tipe_proyek and tipe_proyek in ("dalam", "luar"):
                where_clause = "WHERE p.tipe_proyek = ?"
                params.append(tipe_proyek)
            cursor.execute(f"""
            SELECT 
                p.id, p.nama, p.lokasi, p.status,
                COALESCE(p.tipe_proyek, 'luar') AS tipe_proyek,
                COALESCE((SELECT SUM(pg.volume_m3) FROM pengiriman pg WHERE pg.proyek_id = p.id), 0) AS total_volume_m3,
                COALESCE((SELECT SUM(pi.total_tagihan) FROM proyek_piutang pi WHERE pi.proyek_id = p.id), 0) AS total_tagihan,
                COALESCE((SELECT SUM(pb.nominal) FROM proyek_pembayaran pb WHERE pb.proyek_id = p.id), 0) AS total_bayar,
                (COALESCE((SELECT SUM(pi.total_tagihan) FROM proyek_piutang pi WHERE pi.proyek_id = p.id), 0) - 
                 COALESCE((SELECT SUM(pb.nominal) FROM proyek_pembayaran pb WHERE pb.proyek_id = p.id), 0)) AS sisa_saldo_piutang
            FROM proyek p
            {where_clause}
            ORDER BY 
                COALESCE((SELECT MAX(pi.id) FROM proyek_piutang pi WHERE pi.proyek_id = p.id), 0) DESC,
                COALESCE((SELECT MAX(pi.tanggal) FROM proyek_piutang pi WHERE pi.proyek_id = p.id), '') DESC,
                p.id DESC
            """, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_ringkasan_piutang_proyek(self) -> Dict[str, float]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COALESCE(SUM(total_tagihan), 0) FROM proyek_piutang")
            total_tagihan = cursor.fetchone()[0]
            cursor.execute("SELECT COALESCE(SUM(nominal), 0) FROM proyek_pembayaran")
            total_bayar = cursor.fetchone()[0]
            return {
                "total_tagihan_proyek": float(total_tagihan or 0),
                "total_terbayar": float(total_bayar or 0),
                "sisa_piutang_proyek": float((total_tagihan or 0) - (total_bayar or 0))
            }

    # ==============================================================================
    # PILAR 3: KEUANGAN - KAS KANTOR HARIAN & BIAYA ARMADA
    # ==============================================================================

    def get_kas_kantor_list(
        self,
        start_date: Optional[str] = None, 
        end_date: Optional[str] = None, 
        kategori: Optional[str] = None,
        jenis_transaksi: Optional[str] = None,
        search: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Mengambil riwayat mutasi kas kantor (Masuk & Keluar) dengan saldo berjalan mandiri"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT kk.*, k.no_plat, k.nama_kendaraan, k.jenis_kendaraan
            FROM kas_kantor kk
            LEFT JOIN kendaraan k ON kk.kendaraan_id = k.id
            ORDER BY kk.tanggal ASC, kk.id ASC
            """)
            all_rows = [dict(row) for row in cursor.fetchall()]
            
            running = 0.0
            for r in all_rows:
                jenis = str(r.get("jenis_transaksi") or "").strip()
                nom = float(r.get("nominal") or 0)
                if jenis in ("Masuk", "Modal", "Kas Masuk", "Top Up"):
                    running += nom
                    r["saldo_masuk"] = nom
                    r["saldo_keluar"] = 0.0
                else:
                    running -= nom
                    r["saldo_masuk"] = 0.0
                    r["saldo_keluar"] = nom
                r["saldo_berjalan"] = running

            filtered = []
            for r in all_rows:
                if int(r.get("is_hidden") or 0) == 1:
                    continue
                if start_date and str(r.get("tanggal") or "") < start_date:
                    continue
                if end_date and str(r.get("tanggal") or "") > end_date:
                    continue
                if kategori and kategori != "Semua Kategori":
                    if str(r.get("kategori") or "").strip().lower() != str(kategori).strip().lower():
                        continue
                if jenis_transaksi and jenis_transaksi != "Semua Jenis" and jenis_transaksi != "Semua Mutasi":
                    r_jenis = str(r.get("jenis_transaksi") or "").strip()
                    if "masuk" in jenis_transaksi.lower() or "modal" in jenis_transaksi.lower():
                        if r_jenis not in ("Masuk", "Modal", "Kas Masuk", "Top Up"):
                            continue
                    elif "keluar" in jenis_transaksi.lower() or "pengeluaran" in jenis_transaksi.lower():
                        if r_jenis in ("Masuk", "Modal", "Kas Masuk", "Top Up"):
                            continue
                if search:
                    s = search.strip().lower()
                    fields = [
                        str(r.get("nomor_nota") or ""),
                        str(r.get("kategori") or ""),
                        str(r.get("penerima_toko") or ""),
                        str(r.get("keterangan") or ""),
                        str(r.get("no_plat") or ""),
                        str(r.get("nama_kendaraan") or "")
                    ]
                    if not any(s in f.lower() for f in fields):
                        continue
                filtered.append(r)

            filtered.sort(key=lambda x: (str(x.get("tanggal") or ""), int(x.get("id") or 0)), reverse=True)
            return filtered

    def get_biaya_kendaraan_list(
        self,
        kendaraan_id: Optional[int] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        kategori: Optional[str] = None,
        search: Optional[str] = None,
        driver: Optional[str] = None,
        proyek_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Mengambil riwayat pengeluaran operasional kendaraan lengkap dengan driver & proyek"""
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT kk.*, k.no_plat, k.nama_kendaraan, k.jenis_kendaraan,
                   COALESCE(NULLIF(kk.driver, ''), k.driver_default, '-') AS driver_nama,
                   p.nama AS proyek_nama,
                   pg.no_surat_jalan
            FROM kas_kantor kk
            LEFT JOIN kendaraan k ON kk.kendaraan_id = k.id
            LEFT JOIN proyek p ON kk.proyek_id = p.id
            LEFT JOIN pengiriman pg ON kk.pengiriman_id = pg.id
            WHERE kk.kendaraan_id IS NOT NULL AND COALESCE(kk.is_hidden, 0) = 0
            """
            params = []
            if kendaraan_id and kendaraan_id != -1:
                query += " AND kk.kendaraan_id = ?"
                params.append(kendaraan_id)
            if start_date:
                query += " AND kk.tanggal >= ?"
                params.append(start_date)
            if end_date:
                query += " AND kk.tanggal <= ?"
                params.append(end_date)
            if kategori and kategori != "Semua Kategori":
                query += " AND kk.kategori = ?"
                params.append(kategori)
            if driver and driver != "Semua Driver":
                query += " AND (kk.driver = ? OR (kk.driver IS NULL AND k.driver_default = ?))"
                params.extend([driver, driver])
            if proyek_id and proyek_id != -1:
                query += " AND kk.proyek_id = ?"
                params.append(proyek_id)
            if search:
                query += " AND (kk.nomor_nota LIKE ? OR kk.penerima_toko LIKE ? OR kk.keterangan LIKE ? OR k.no_plat LIKE ? OR k.nama_kendaraan LIKE ? OR kk.driver LIKE ? OR k.driver_default LIKE ? OR pg.no_surat_jalan LIKE ?)"
                s_val = f"%{search}%"
                params.extend([s_val, s_val, s_val, s_val, s_val, s_val, s_val, s_val])
                
            query += " ORDER BY kk.tanggal DESC, kk.id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_biaya_kendaraan_by_id(self, biaya_id: int) -> Optional[Dict[str, Any]]:
        """Mengambil rincian detail 1 transaksi biaya operasional kendaraan"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT kk.*, k.no_plat, k.nama_kendaraan, k.jenis_kendaraan, k.kapasitas_m3, k.status AS status_kendaraan,
                   COALESCE(NULLIF(kk.driver, ''), k.driver_default, '-') AS driver_nama,
                   p.nama AS proyek_nama, p.lokasi AS proyek_lokasi,
                   pg.no_surat_jalan, pg.volume_m3 AS pengiriman_volume, pg.tujuan_pengiriman AS pengiriman_tujuan
            FROM kas_kantor kk
            LEFT JOIN kendaraan k ON kk.kendaraan_id = k.id
            LEFT JOIN proyek p ON kk.proyek_id = p.id
            LEFT JOIN pengiriman pg ON kk.pengiriman_id = pg.id
            WHERE kk.id = ?
            """, (biaya_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_all_drivers(self) -> List[str]:
        """Mendapatkan daftar semua nama driver/supir unik dari armada dan transaksi operasional"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT DISTINCT TRIM(driver_default) AS d_name FROM kendaraan WHERE driver_default IS NOT NULL AND TRIM(driver_default) != ''
            UNION
            SELECT DISTINCT TRIM(driver) AS d_name FROM kas_kantor WHERE driver IS NOT NULL AND TRIM(driver) != ''
            ORDER BY d_name ASC
            """)
            return [row[0] for row in cursor.fetchall() if row[0]]

    def get_rekap_biaya_per_kendaraan(
        self,
        start_date: Optional[str] = None, 
        end_date: Optional[str] = None,
        jenis_kendaraan: Optional[str] = None,
        search: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Rekapitulasi total biaya operasional per armada (BBM, Servis, Lain-lain, dan Frekuensi)"""
        with get_connection() as conn:
            cursor = conn.cursor()
            conds = []
            params = []
            if start_date:
                conds.append("kk.tanggal >= ?")
                params.append(start_date)
            if end_date:
                conds.append("kk.tanggal <= ?")
                params.append(end_date)
            conds.append("COALESCE(kk.is_hidden, 0) = 0")
            where_join = (" AND " + " AND ".join(conds)) if conds else ""
            
            query = f"""
            SELECT 
                k.id AS kendaraan_id,
                k.no_plat,
                k.nama_kendaraan,
                k.jenis_kendaraan,
                k.status,
                k.driver_default,
                COALESCE(SUM(kk.nominal), 0) AS total_biaya,
                COALESCE(SUM(CASE WHEN kk.kategori LIKE '%BBM%' OR kk.kategori LIKE '%Solar%' THEN kk.nominal ELSE 0 END), 0) AS total_bbm,
                COALESCE(SUM(CASE WHEN kk.kategori LIKE '%Servis%' OR kk.kategori LIKE '%Bengkel%' OR kk.kategori LIKE '%Sparepart%' OR kk.kategori LIKE '%Oli%' THEN kk.nominal ELSE 0 END), 0) AS total_servis,
                COALESCE(SUM(CASE WHEN kk.kategori NOT LIKE '%BBM%' AND kk.kategori NOT LIKE '%Solar%' AND kk.kategori NOT LIKE '%Servis%' AND kk.kategori NOT LIKE '%Bengkel%' AND kk.kategori NOT LIKE '%Sparepart%' AND kk.kategori NOT LIKE '%Oli%' AND kk.nominal IS NOT NULL THEN kk.nominal ELSE 0 END), 0) AS total_lainnya,
                COUNT(kk.id) AS frekuensi_transaksi
            FROM kendaraan k
            LEFT JOIN kas_kantor kk ON k.id = kk.kendaraan_id {where_join}
            WHERE 1=1
            """
            k_params = []
            if jenis_kendaraan and jenis_kendaraan != "Semua Jenis":
                query += " AND k.jenis_kendaraan = ?"
                k_params.append(jenis_kendaraan)
            if search:
                query += " AND (k.no_plat LIKE ? OR k.nama_kendaraan LIKE ? OR k.driver_default LIKE ?)"
                s_val = f"%{search}%"
                k_params.extend([s_val, s_val, s_val])
                
            query += " GROUP BY k.id ORDER BY total_biaya DESC, k.nama_kendaraan ASC"
            cursor.execute(query, params + k_params)
            return [dict(row) for row in cursor.fetchall()]

    def get_stat_keuangan_kendaraan(self) -> Dict[str, Any]:
        """Ringkasan KPI keuangan operasional armada"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cur_month = datetime.now().strftime("%Y-%m")
            
            cursor.execute("""
            SELECT 
                COALESCE(SUM(nominal), 0) AS total_bulan_ini,
                COALESCE(SUM(CASE WHEN kategori LIKE '%BBM%' OR kategori LIKE '%Solar%' THEN nominal ELSE 0 END), 0) AS bbm_bulan_ini,
                COALESCE(SUM(CASE WHEN kategori LIKE '%Servis%' OR kategori LIKE '%Bengkel%' OR kategori LIKE '%Sparepart%' OR kategori LIKE '%Oli%' THEN nominal ELSE 0 END), 0) AS servis_bulan_ini,
                COALESCE(SUM(CASE WHEN kategori NOT LIKE '%BBM%' AND kategori NOT LIKE '%Solar%' AND kategori NOT LIKE '%Servis%' AND kategori NOT LIKE '%Bengkel%' AND kategori NOT LIKE '%Sparepart%' AND kategori NOT LIKE '%Oli%' THEN nominal ELSE 0 END), 0) AS lainnya_bulan_ini,
                COUNT(id) AS jumlah_transaksi
            FROM kas_kantor
            WHERE kendaraan_id IS NOT NULL AND strftime('%Y-%m', tanggal) = ?
            """, (cur_month,))
            row = cursor.fetchone()
            
            cursor.execute("SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor WHERE kendaraan_id IS NOT NULL")
            total_all = cursor.fetchone()[0]
            
            return {
                "total_bulan_ini": float(row["total_bulan_ini"] or 0) if row else 0.0,
                "bbm_bulan_ini": float(row["bbm_bulan_ini"] or 0) if row else 0.0,
                "servis_bulan_ini": float(row["servis_bulan_ini"] or 0) if row else 0.0,
                "lainnya_bulan_ini": float(row["lainnya_bulan_ini"] or 0) if row else 0.0,
                "jumlah_transaksi": int(row["jumlah_transaksi"] or 0) if row else 0,
                "total_all_time": float(total_all or 0)
            }

    def get_ringkasan_kas_kantor(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, float]:
        """Menghitung ringkasan kas kantor mandiri: Saldo Tersedia, Total Modal/Masuk, Total Pengeluaran Kantor, Total Biaya Operasional Armada"""
        with get_connection() as conn:
            cursor = conn.cursor()
            month_prefix = datetime.now().strftime("%Y-%m")

            # 1. Total Seluruh Waktu (All Time)
            cursor.execute("""
            SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor 
            WHERE jenis_transaksi IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up')
            """)
            total_masuk_all = float(cursor.fetchone()[0] or 0)

            cursor.execute("""
            SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor 
            WHERE (jenis_transaksi NOT IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up') OR jenis_transaksi IS NULL)
            """)
            total_keluar_all = float(cursor.fetchone()[0] or 0)

            # Biaya Operasional Armada (BBM, Solar, Servis, Sparepart, Kendaraan)
            cursor.execute("""
            SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor 
            WHERE (jenis_transaksi NOT IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up') OR jenis_transaksi IS NULL)
              AND (kendaraan_id IS NOT NULL 
                   OR LOWER(kategori) LIKE '%bbm%' 
                   OR LOWER(kategori) LIKE '%solar%'
                   OR LOWER(kategori) LIKE '%servis%'
                   OR LOWER(kategori) LIKE '%bengkel%'
                   OR LOWER(kategori) LIKE '%sparepart%'
                   OR LOWER(kategori) LIKE '%ban%'
                   OR LOWER(kategori) LIKE '%oli%'
                   OR LOWER(kategori) LIKE '%uang jalan%')
            """)
            total_armada_all = float(cursor.fetchone()[0] or 0)

            # Pengeluaran Kantor Murni (Non-Armada: ATK, Konsumsi, Listrik, Retribusi, dll)
            total_kantor_murni_all = max(0.0, total_keluar_all - total_armada_all)

            saldo_kas_kantor = total_masuk_all - total_keluar_all

            # 2. Bulan Berjalan
            cursor.execute("""
            SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor 
            WHERE (jenis_transaksi NOT IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up') OR jenis_transaksi IS NULL)
              AND tanggal LIKE ?
            """, (f"{month_prefix}%",))
            total_bulan_keluar = float(cursor.fetchone()[0] or 0)

            cursor.execute("""
            SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor 
            WHERE jenis_transaksi IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up')
              AND tanggal LIKE ?
            """, (f"{month_prefix}%",))
            total_bulan_masuk = float(cursor.fetchone()[0] or 0)

            cursor.execute("""
            SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor 
            WHERE (jenis_transaksi NOT IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up') OR jenis_transaksi IS NULL)
              AND (kendaraan_id IS NOT NULL 
                   OR LOWER(kategori) LIKE '%bbm%' 
                   OR LOWER(kategori) LIKE '%solar%'
                   OR LOWER(kategori) LIKE '%servis%'
                   OR LOWER(kategori) LIKE '%bengkel%'
                   OR LOWER(kategori) LIKE '%sparepart%'
                   OR LOWER(kategori) LIKE '%ban%'
                   OR LOWER(kategori) LIKE '%oli%'
                   OR LOWER(kategori) LIKE '%uang jalan%')
              AND tanggal LIKE ?
            """, (f"{month_prefix}%",))
            total_bulan_armada = float(cursor.fetchone()[0] or 0)

            # 3. Filter Periode Jika Ada
            query_in = "SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor WHERE jenis_transaksi IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up')"
            query_out = "SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor WHERE (jenis_transaksi NOT IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up') OR jenis_transaksi IS NULL)"
            query_armada = """SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor 
            WHERE (jenis_transaksi NOT IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up') OR jenis_transaksi IS NULL)
              AND (kendaraan_id IS NOT NULL 
                   OR LOWER(kategori) LIKE '%bbm%' 
                   OR LOWER(kategori) LIKE '%solar%'
                   OR LOWER(kategori) LIKE '%servis%'
                   OR LOWER(kategori) LIKE '%bengkel%'
                   OR LOWER(kategori) LIKE '%sparepart%'
                   OR LOWER(kategori) LIKE '%ban%'
                   OR LOWER(kategori) LIKE '%oli%'
                   OR LOWER(kategori) LIKE '%uang jalan%')"""
            params = []
            if start_date:
                query_in += " AND tanggal >= ?"
                query_out += " AND tanggal >= ?"
                query_armada += " AND tanggal >= ?"
                params.append(start_date)
            if end_date:
                query_in += " AND tanggal <= ?"
                query_out += " AND tanggal <= ?"
                query_armada += " AND tanggal <= ?"
                params.append(end_date)
                
            cursor.execute(query_in, params)
            periode_masuk = float(cursor.fetchone()[0] or 0)
            cursor.execute(query_out, params)
            periode_keluar = float(cursor.fetchone()[0] or 0)
            cursor.execute(query_armada, params)
            periode_armada = float(cursor.fetchone()[0] or 0)
            periode_kantor = max(0.0, periode_keluar - periode_armada)

            return {
                "saldo_kas_kantor": saldo_kas_kantor,
                "total_modal_masuk": total_masuk_all,
                "total_pengeluaran": total_keluar_all,
                "total_pengeluaran_kantor": total_kantor_murni_all,
                "total_pengeluaran_kantor_murni": total_kantor_murni_all,
                "total_biaya_operasional_armada": total_armada_all,
                "total_armada": total_armada_all,
                "total_kas_kantor": total_keluar_all,  # Kompatibilitas mundur
                "total_kas_kantor_bulan_ini": total_bulan_keluar,
                "total_masuk_bulan_ini": total_bulan_masuk,
                "total_armada_bulan_ini": total_bulan_armada,
                "periode_masuk": periode_masuk,
                "periode_keluar": periode_keluar,
                "periode_armada": periode_armada,
                "periode_kantor": periode_kantor,
                "periode_selisih": periode_masuk - periode_keluar
            }

    # ==============================================================================
    # PILAR 4: KEUANGAN - GAJI KARYAWAN
    # ==============================================================================

    def get_gaji_karyawan_list(self, start_date: Optional[str] = None, end_date: Optional[str] = None, periode: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = "SELECT * FROM gaji_karyawan WHERE 1=1"
            params = []
            if start_date:
                query += " AND tanggal_bayar >= ?"
                params.append(start_date)
            if end_date:
                query += " AND tanggal_bayar <= ?"
                params.append(end_date)
            if periode:
                query += " AND periode_gaji LIKE ?"
                params.append(f"%{periode.strip()}%")
                
            query += " ORDER BY tanggal_bayar DESC, id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_ringkasan_gaji_karyawan(self) -> Dict[str, float]:
        with get_connection() as conn:
            cursor = conn.cursor()
            month_prefix = datetime.now().strftime("%Y-%m")
            cursor.execute("SELECT COALESCE(SUM(total_dibayar), 0) FROM gaji_karyawan")
            total_semua = cursor.fetchone()[0]
            cursor.execute("SELECT COALESCE(SUM(total_dibayar), 0) FROM gaji_karyawan WHERE tanggal_bayar LIKE ?", (f"{month_prefix}%",))
            total_bulan = cursor.fetchone()[0]
            return {
                "total_gaji": float(total_semua or 0),
                "total_gaji_bulan_ini": float(total_bulan or 0)
            }

    # ==============================================================================
    # BUKU KAS UTAMA & SALDO KAS TERPADU (SINGLE SOURCE OF TRUTH)
    # ==============================================================================

    def get_saldo_kas(self, start_date: Optional[str] = None, end_date: Optional[str] = None, search: Optional[str] = None, kategori: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = "SELECT * FROM saldo_kas WHERE COALESCE(is_hidden, 0) = 0"
            params = []
            if start_date:
                query += " AND tanggal >= ?"
                params.append(start_date)
            if end_date:
                query += " AND tanggal <= ?"
                params.append(end_date)
            if kategori and kategori != "Semua Kategori":
                if kategori in ("Piutang Material", "Pembayaran Material", "Pembayaran Semen"):
                    query += " AND kategori IN ('Piutang Material', 'Pembayaran Material', 'Pembayaran Semen')"
                else:
                    query += " AND kategori = ?"
                    params.append(kategori)
            if search:
                query += " AND (keterangan LIKE ? OR kategori LIKE ?)"
                s = f"%{search.strip()}%"
                params.extend([s, s])
                
            query += " ORDER BY tanggal DESC, id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_ringkasan_kas(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, float]:
        with get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("SELECT total_saldo FROM saldo_kas ORDER BY tanggal DESC, id DESC LIMIT 1")
            last_row = cursor.fetchone()
            saldo_akhir = float(last_row["total_saldo"] or 0) if last_row else 0.0

            cursor.execute("SELECT COALESCE(SUM(saldo_masuk), 0) FROM saldo_kas WHERE kategori = 'Pembayaran Proyek'")
            total_in_proyek = float(cursor.fetchone()[0] or 0)

            cursor.execute("SELECT COALESCE(SUM(saldo_keluar), 0) FROM saldo_kas WHERE kategori IN ('Piutang Material', 'Pembayaran Material', 'Pembayaran Semen')")
            total_out_semen = float(cursor.fetchone()[0] or 0)

            cursor.execute("""
            SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor 
            WHERE (kendaraan_id IS NOT NULL 
               OR LOWER(kategori) LIKE '%bbm%' 
               OR LOWER(kategori) LIKE '%solar%'
               OR LOWER(kategori) LIKE '%servis%'
               OR LOWER(kategori) LIKE '%bengkel%'
               OR LOWER(kategori) LIKE '%sparepart%'
               OR LOWER(kategori) LIKE '%ban%'
               OR LOWER(kategori) LIKE '%uang jalan%')
            """)
            total_out_kendaraan = float(cursor.fetchone()[0] or 0)

            cursor.execute("SELECT COALESCE(SUM(nominal), 0) FROM kas_kantor WHERE (jenis_transaksi NOT IN ('Masuk', 'Modal', 'Kas Masuk', 'Top Up') OR jenis_transaksi IS NULL)")
            total_out_kantor = float(cursor.fetchone()[0] or 0)
            total_out_kantor_murni = max(0.0, total_out_kantor - total_out_kendaraan)

            cursor.execute("SELECT COALESCE(SUM(saldo_keluar), 0) FROM saldo_kas WHERE kategori = 'Gaji Karyawan'")
            total_out_gaji = float(cursor.fetchone()[0] or 0)

            cursor.execute("SELECT COALESCE(SUM(saldo_masuk), 0) FROM saldo_kas WHERE kategori IN ('Modal', 'Modal Awal', 'Kas Masuk Lain', 'Setoran Pemilik / Investor')")
            total_in_modal = float(cursor.fetchone()[0] or 0)

            query_in = "SELECT COALESCE(SUM(saldo_masuk), 0) FROM saldo_kas WHERE 1=1"
            query_out = "SELECT COALESCE(SUM(saldo_keluar), 0) FROM saldo_kas WHERE 1=1"
            params = []
            if start_date:
                query_in += " AND tanggal >= ?"
                query_out += " AND tanggal >= ?"
                params.append(start_date)
            if end_date:
                query_in += " AND tanggal <= ?"
                query_out += " AND tanggal <= ?"
                params.append(end_date)
                
            cursor.execute(query_in, params)
            periode_masuk = float(cursor.fetchone()[0] or 0)
            cursor.execute(query_out, params)
            periode_keluar = float(cursor.fetchone()[0] or 0)

            return {
                "saldo_akhir": saldo_akhir,
                "total_in_proyek": total_in_proyek,
                "total_out_semen": total_out_semen,
                "total_out_kantor": total_out_kantor,
                "total_out_kantor_murni": total_out_kantor_murni,
                "total_out_kendaraan": total_out_kendaraan,
                "total_out_gaji": total_out_gaji,
                "total_in_modal": total_in_modal,
                "periode_masuk": periode_masuk,
                "periode_keluar": periode_keluar,
                "periode_selisih": periode_masuk - periode_keluar
            }
