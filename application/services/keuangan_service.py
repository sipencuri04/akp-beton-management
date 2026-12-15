from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime, timedelta
from infrastructure.database.connection import get_connection
from infrastructure.database.repositories.keuangan_repository import KeuanganRepository


def recalculate_master_kas_balances(cursor):
    """
    Logika Penjaga Konsistensi Saldo Kas Plant Buku Besar (Anti Selisih).
    Mengumpulkan seluruh mutasi riil kas utama:
    1. (+) Pembayaran Proyek (proyek_pembayaran)
    2. (+) Modal Kas Plant / Kas Manual Masuk (saldo_kas where referensi_tipe = 'manual' or null)
    3. (-) Pembayaran Cicilan Semen (pembayaran_semen_cicilan)
    4. (-) Pembayaran Gaji Karyawan (gaji_karyawan)
    (Kas Kantor Harian dikelola terpisah dengan saldo & modal mandiri).
    Lalu menyusun Buku Kas Umum secara kronologis tanggal dan menghitung running balance.
    """
    # 1. Hapus entri turunan otomatis lama dari saldo_kas
    cursor.execute("DELETE FROM saldo_kas WHERE referensi_tipe IN ('proyek_bayar', 'semen_bayar', 'gaji', 'kas_kantor')")
    
    # 2. Masukkan kembali mutasi dari Pembayaran Proyek
    cursor.execute("""
    SELECT pb.id, pb.tanggal, pb.nominal, pb.metode, pb.keterangan, p.nama AS proyek_nama 
    FROM proyek_pembayaran pb
    JOIN proyek p ON pb.proyek_id = p.id
    """)
    for pb in cursor.fetchall():
        ket = f"Penerimaan Pembayaran {pb['proyek_nama']} ({pb['metode']})"
        if pb["keterangan"]: ket += f" - {pb['keterangan']}"
        cursor.execute("""
        INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id, is_hidden)
        VALUES (?, ?, ?, 0, 0, 'Pembayaran Proyek', 'proyek_bayar', ?, 0)
        """, (pb["tanggal"], ket, pb["nominal"], pb["id"]))

    # 3. Masukkan kembali mutasi dari Pembayaran Semen / Material
    cursor.execute("""
    SELECT c.id, c.tanggal, c.nominal, c.metode, c.keterangan, p.supplier, p.no_order
    FROM pembayaran_semen_cicilan c
    LEFT JOIN pembayaran_semen p ON c.pembayaran_semen_id = p.id
    """)
    for sc in cursor.fetchall():
        ket = f"Pembayaran Material {sc['supplier'] or 'Supplier'} ({sc['no_order'] or 'DO'}) via {sc['metode']}"
        if sc["keterangan"]: ket += f" - {sc['keterangan']}"
        cursor.execute("""
        INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id, is_hidden)
        VALUES (?, ?, 0, ?, 0, 'Piutang Material', 'semen_bayar', ?, 0)
        """, (sc["tanggal"], ket, sc["nominal"], sc["id"]))

    # 4. Masukkan kembali mutasi dari Gaji Karyawan
    cursor.execute("SELECT id, tanggal_bayar, periode_gaji, nama_karyawan, jabatan, total_dibayar, keterangan FROM gaji_karyawan")
    for gj in cursor.fetchall():
        ket = f"Gaji {gj['nama_karyawan']} ({gj['jabatan'] or 'Karyawan'}) - Periode {gj['periode_gaji']}"
        cursor.execute("""
        INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id, is_hidden)
        VALUES (?, ?, 0, ?, 0, 'Gaji Karyawan', 'gaji', ?, 0)
        """, (gj["tanggal_bayar"], ket, gj["total_dibayar"], gj["id"]))

    # 5. Urutkan seluruh saldo_kas dan hitung total_saldo running balance secara batch cepat
    cursor.execute("SELECT id, saldo_masuk, saldo_keluar FROM saldo_kas ORDER BY tanggal ASC, id ASC")
    all_rows = cursor.fetchall()
    running = 0.0
    updates = []
    for r in all_rows:
        running += (float(r["saldo_masuk"] or 0) - float(r["saldo_keluar"] or 0))
        updates.append((running, r["id"]))
    if updates:
        cursor.executemany("UPDATE saldo_kas SET total_saldo = ? WHERE id = ?", updates)


class KeuanganService:
    """Service layer untuk manajemen keuangan: hutang semen, piutang proyek, kas kantor, gaji, dan kas plant"""

    def __init__(self, keuangan_repo: Optional[KeuanganRepository] = None):
        self.repo = keuangan_repo or KeuanganRepository()

    # ==============================================================================
    # PILAR 1: KEUANGAN - HUTANG & PEMBAYARAN SEMEN SUPPLIER
    # ==============================================================================

    def catat_order_semen(
        self,
        tanggal_order: str, 
        tanggal_datang: str, 
        jumlah_ton: float, 
        harga_per_ton: float, 
        supplier: str = "", 
        no_order: str = "", 
        keterangan: str = "", 
        kategori_piutang: str = "kantor", 
        material_id: Optional[int] = None,
        jatuh_tempo: str = ""
    ) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            total_harga = jumlah_ton * harga_per_ton
            clean_kat = "perusahaan" if str(kategori_piutang).strip().lower() == "perusahaan" else "kantor"
            
            actual_jt = str(jatuh_tempo or "").strip()
            if not actual_jt:
                try:
                    base_dt = datetime.strptime(tanggal_datang or tanggal_order, "%Y-%m-%d")
                    actual_jt = (base_dt + timedelta(days=14)).strftime("%Y-%m-%d")
                except Exception:
                    actual_jt = tanggal_datang or tanggal_order

            cursor.execute("""
            INSERT INTO pembayaran_semen (no_order, supplier, tanggal_order, tanggal_datang, jumlah_ton, harga_per_ton, total_harga, keterangan, kategori_piutang, material_id, jatuh_tempo)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (no_order.strip(), supplier.strip() or "Supplier Material", tanggal_order, tanggal_datang, jumlah_ton, harga_per_ton, total_harga, keterangan.strip(), clean_kat, material_id, actual_jt))
            conn.commit()
            return cursor.lastrowid

    def catat_cicilan_semen(
        self,
        pembayaran_semen_id: Optional[int], 
        tanggal: str, 
        nominal: float, 
        metode: str = "Transfer", 
        keterangan: str = ""
    ) -> int:
        """Mencatat pembayaran semen ke supplier dan otomatis memotong Saldo Kas Plant"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO pembayaran_semen_cicilan (pembayaran_semen_id, tanggal, nominal, metode, keterangan)
            VALUES (?, ?, ?, ?, ?)
            """, (pembayaran_semen_id, tanggal, nominal, metode.strip(), keterangan.strip()))
            cicilan_id = cursor.lastrowid

            recalculate_master_kas_balances(cursor)
            conn.commit()
            return cicilan_id

    def hapus_order_semen(self, order_id: int, mode: str = "permanen") -> Tuple[bool, str]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT supplier, no_order, tanggal_order FROM pembayaran_semen WHERE id = ?", (order_id,))
            p_row = cursor.fetchone()
            
            cursor.execute("SELECT COALESCE(SUM(nominal), 0) FROM pembayaran_semen_cicilan WHERE pembayaran_semen_id = ?", (order_id,))
            tot_bayar = float(cursor.fetchone()[0] or 0)

            if mode == "permanen" and tot_bayar > 0 and p_row:
                supp_name = p_row["supplier"] or "Supplier Material"
                no_do = p_row["no_order"] or "DO"
                ket = f"Pengeluaran Material Historis ({supp_name} - {no_do})"
                cursor.execute("""
                INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id, is_hidden)
                VALUES (?, ?, 0, ?, 0, 'Piutang Material', 'manual', NULL, 0)
                """, (p_row["tanggal_order"], ket, tot_bayar))

            cursor.execute("DELETE FROM pembayaran_semen_cicilan WHERE pembayaran_semen_id = ?", (order_id,))
            cursor.execute("UPDATE stok_masuk SET pembayaran_semen_id = NULL WHERE pembayaran_semen_id = ?", (order_id,))
            cursor.execute("DELETE FROM pembayaran_semen WHERE id = ?", (order_id,))
            recalculate_master_kas_balances(cursor)
            conn.commit()
            if mode == "kembalikan_saldo":
                return True, "Data tagihan material berhasil dihapus dan saldo kas telah dikembalikan."
            return True, "Data tagihan material berhasil dihapus secara permanen (saldo kas tetap terpotong)."

    def hapus_cicilan_semen(self, cicilan_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT c.nominal, c.tanggal, c.keterangan, c.metode, c.pembayaran_semen_id, p.supplier FROM pembayaran_semen_cicilan c LEFT JOIN pembayaran_semen p ON c.pembayaran_semen_id = p.id WHERE c.id = ?", (cicilan_id,))
            c_row = cursor.fetchone()
            if not c_row:
                return False, "Data pembayaran material tidak ditemukan."
                
            nominal_cicilan = float(c_row["nominal"] or 0)
            parent_id = c_row["pembayaran_semen_id"]
            
            if mode == "permanen":
                # 1. Sesuaikan total_harga pada parent DO agar sisa hutang tidak naik/kembali lagi
                if parent_id:
                    cursor.execute("UPDATE pembayaran_semen SET total_harga = MAX(0, total_harga - ?) WHERE id = ?", (nominal_cicilan, parent_id))
                
                # 2. Catat mutasi kas keluar manual agar saldo kas tetap terpotong
                supp_name = c_row["supplier"] or "Supplier Material"
                ket = f"Pengeluaran Material Historis ({supp_name}) - {c_row['metode'] or 'Transfer'}"
                if c_row["keterangan"]: ket += f" - {c_row['keterangan']}"
                cursor.execute("""
                INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id, is_hidden)
                VALUES (?, ?, 0, ?, 0, 'Piutang Material', 'manual', NULL, 0)
                """, (c_row["tanggal"], ket, nominal_cicilan))

            # Hapus cicilan dari tabel agar bersih dari riwayat
            cursor.execute("DELETE FROM pembayaran_semen_cicilan WHERE id = ?", (cicilan_id,))
            recalculate_master_kas_balances(cursor)
            conn.commit()
            if mode == "kembalikan_saldo":
                return True, "Data pembayaran material berhasil dihapus dan saldo kas telah disesuaikan."
            return True, "Data pembayaran material berhasil dihapus (saldo kas tetap terpotong dan hutang tidak berubah)."

    def get_pembayaran_semen_list(self, kategori_piutang: Optional[str] = None, search: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repo.get_pembayaran_semen_list(kategori_piutang, search)

    def get_cicilan_semen_list(self, order_id: Optional[int] = None) -> List[Dict[str, Any]]:
        return self.repo.get_cicilan_semen_list(order_id)

    def get_ringkasan_hutang_semen(self, kategori_piutang: Optional[str] = None) -> Dict[str, float]:
        return self.repo.get_ringkasan_hutang_semen(kategori_piutang)

    # ==============================================================================
    # PILAR 2: KEUANGAN - PIUTANG & PEMBAYARAN PROYEK KLIEN
    # ==============================================================================

    def catat_piutang_proyek_manual(
        self,
        proyek_id: int, 
        tanggal: str, 
        total_tagihan: float, 
        no_surat_jalan: str = "", 
        mutu_beton_kode: str = "", 
        volume_m3: float = 0.0, 
        harga_satuan_m3: float = 0.0, 
        keterangan: str = ""
    ) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO proyek_piutang (proyek_id, tanggal, no_surat_jalan, mutu_beton_kode, volume_m3, harga_satuan_m3, total_tagihan, keterangan)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (proyek_id, tanggal, no_surat_jalan.strip(), mutu_beton_kode.strip(), volume_m3, harga_satuan_m3, total_tagihan, keterangan.strip()))
            piutang_id = cursor.lastrowid
            conn.commit()
            return piutang_id

    def catat_pembayaran_proyek(
        self,
        proyek_id: int, 
        tanggal: str, 
        nominal: float, 
        metode: str = "Transfer Bank", 
        nomor_bukti: str = "", 
        keterangan: str = ""
    ) -> int:
        """Mencatat penerimaan pembayaran dari klien proyek dan otomatis menambah Saldo Kas Plant"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO proyek_pembayaran (proyek_id, tanggal, nominal, metode, nomor_bukti, keterangan)
            VALUES (?, ?, ?, ?, ?, ?)
            """, (proyek_id, tanggal, nominal, metode.strip(), nomor_bukti.strip(), keterangan.strip()))
            bayar_id = cursor.lastrowid

            recalculate_master_kas_balances(cursor)
            conn.commit()
            return bayar_id

    def hapus_piutang_proyek(self, piutang_id: int) -> Tuple[bool, str]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM proyek_piutang WHERE id = ?", (piutang_id,))
            conn.commit()
            return True, "Tagihan piutang proyek berhasil dihapus."

    def hapus_pembayaran_proyek(self, pembayaran_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT pb.nominal, pb.tanggal, pb.metode, pb.keterangan, pb.proyek_id, p.nama AS proyek_nama FROM proyek_pembayaran pb JOIN proyek p ON pb.proyek_id = p.id WHERE pb.id = ?", (pembayaran_id,))
            pb_row = cursor.fetchone()
            if not pb_row:
                return False, "Data pembayaran proyek tidak ditemukan."
                
            nominal_bayar = float(pb_row["nominal"] or 0)
            p_id = pb_row["proyek_id"]
            
            if mode == "permanen":
                # 1. Sesuaikan piutang proyek agar sisa piutang tidak naik/kembali lagi
                if p_id:
                    cursor.execute("""
                    INSERT INTO proyek_piutang (proyek_id, tanggal, total_tagihan, keterangan)
                    VALUES (?, ?, ?, ?)
                    """, (p_id, pb_row["tanggal"], -nominal_bayar, f"Penyesuaian Penghapusan Dokumen Pembayaran ({pb_row['metode'] or '-'})"))
                
                # 2. Catat penerimaan kas manual agar saldo kas tetap tercatat
                ket = f"Penerimaan Proyek Historis ({pb_row['proyek_nama']}) - {pb_row['metode']}"
                if pb_row["keterangan"]: ket += f" - {pb_row['keterangan']}"
                cursor.execute("""
                INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id, is_hidden)
                VALUES (?, ?, ?, 0, 0, 'Pembayaran Proyek', 'manual', NULL, 0)
                """, (pb_row["tanggal"], ket, nominal_bayar))
                
            cursor.execute("DELETE FROM proyek_pembayaran WHERE id = ?", (pembayaran_id,))
            recalculate_master_kas_balances(cursor)
            conn.commit()
            if mode == "kembalikan_saldo":
                return True, "Catatan pembayaran proyek berhasil dihapus dan saldo kas telah disesuaikan."
            return True, "Catatan pembayaran proyek berhasil dihapus (saldo kas dan sisa piutang tetap terjaga)."

    def get_proyek_piutang_list(self, proyek_id: Optional[int] = None, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repo.get_proyek_piutang_list(proyek_id, start_date, end_date)

    def get_proyek_pembayaran_list(self, proyek_id: Optional[int] = None, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repo.get_proyek_pembayaran_list(proyek_id, start_date, end_date)

    def get_rekap_saldo_per_proyek(self, tipe_proyek: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repo.get_rekap_saldo_per_proyek(tipe_proyek)

    def get_ringkasan_piutang_proyek(self) -> Dict[str, float]:
        return self.repo.get_ringkasan_piutang_proyek()

    # ==============================================================================
    # PILAR 3: KEUANGAN - KAS KANTOR HARIAN & BIAYA ARMADA
    # ==============================================================================

    def catat_kas_kantor(
        self,
        tanggal: str, 
        nominal: Any = 0.0, 
        kategori: str = "Operasional", 
        nomor_nota: str = "", 
        penerima_toko: str = "", 
        keterangan: str = "", 
        lampiran_foto: str = "",
        kendaraan_id: Optional[int] = None,
        driver: Optional[str] = None,
        proyek_id: Optional[int] = None,
        pengiriman_id: Optional[int] = None,
        jenis_transaksi: str = "Pengeluaran"
    ) -> int:
        """Mencatat nota pengeluaran operasional harian kantor / kendaraan (Kas Kantor Berdiri Sendiri)"""
        if isinstance(nominal, str) and isinstance(nomor_nota, (int, float)):
            actual_nota = str(nominal).strip()
            actual_kategori = str(kategori).strip()
            actual_nominal = float(nomor_nota)
            actual_penerima = str(penerima_toko).strip()
            actual_ket = str(keterangan).strip()
            actual_foto = str(lampiran_foto).strip()
        else:
            actual_nominal = float(nominal or 0)
            actual_kategori = str(kategori or "").strip()
            actual_nota = str(nomor_nota or "").strip()
            actual_penerima = str(penerima_toko or "").strip()
            actual_ket = str(keterangan or "").strip()
            actual_foto = str(lampiran_foto or "").strip()

        actual_driver = str(driver).strip() if driver else None

        with get_connection() as conn:
            cursor = conn.cursor()
            if not actual_driver and kendaraan_id:
                cursor.execute("SELECT driver_default FROM kendaraan WHERE id = ?", (kendaraan_id,))
                row_k = cursor.fetchone()
                if row_k and row_k[0]:
                    actual_driver = str(row_k[0]).strip()

            cursor.execute("""
            INSERT INTO kas_kantor (tanggal, nomor_nota, kategori, nominal, penerima_toko, keterangan, lampiran_foto, kendaraan_id, driver, proyek_id, pengiriman_id, jenis_transaksi)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (tanggal, actual_nota, actual_kategori, actual_nominal, actual_penerima, actual_ket, actual_foto, kendaraan_id, actual_driver, proyek_id, pengiriman_id, jenis_transaksi))
            kk_id = cursor.lastrowid

            if pengiriman_id:
                cursor.execute("UPDATE pengiriman SET status_bbm = 'Sudah Diisi' WHERE id = ?", (pengiriman_id,))

            conn.commit()
            return kk_id

    def catat_modal_kas_kantor(
        self,
        tanggal: str, 
        nominal: float, 
        kategori: str = "Modal Kas Kantor",
        sumber_dana: str = "", 
        nomor_nota: str = "", 
        keterangan: str = ""
    ) -> int:
        """Mencatat modal masuk / setoran dana / drop dana kas kecil kantor"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO kas_kantor (tanggal, nomor_nota, kategori, nominal, penerima_toko, keterangan, lampiran_foto, kendaraan_id, driver, proyek_id, pengiriman_id, jenis_transaksi)
            VALUES (?, ?, ?, ?, ?, ?, '', NULL, NULL, NULL, NULL, 'Masuk')
            """, (tanggal, nomor_nota.strip(), kategori.strip(), float(nominal or 0), sumber_dana.strip(), keterangan.strip()))
            kk_id = cursor.lastrowid
            conn.commit()
            return kk_id

    def update_kas_kantor(
        self,
        kas_kantor_id: int, 
        tanggal: str, 
        nominal: float, 
        kategori: str = "Operasional",
        nomor_nota: str = "", 
        penerima_toko: str = "", 
        keterangan: str = "",
        lampiran_foto: str = "", 
        kendaraan_id: Optional[int] = None,
        driver: Optional[str] = None, 
        proyek_id: Optional[int] = None,
        pengiriman_id: Optional[int] = None,
        jenis_transaksi: Optional[str] = None
    ) -> bool:
        """Memperbarui data kas kantor / kendaraan"""
        with get_connection() as conn:
            cursor = conn.cursor()
            actual_driver = str(driver).strip() if driver else None
            if not actual_driver and kendaraan_id:
                cursor.execute("SELECT driver_default FROM kendaraan WHERE id = ?", (kendaraan_id,))
                row_k = cursor.fetchone()
                if row_k and row_k[0]:
                    actual_driver = str(row_k[0]).strip()

            if jenis_transaksi:
                cursor.execute("""
                UPDATE kas_kantor
                SET tanggal = ?, nomor_nota = ?, kategori = ?, nominal = ?, penerima_toko = ?, keterangan = ?, lampiran_foto = ?, kendaraan_id = ?, driver = ?, proyek_id = ?, pengiriman_id = ?, jenis_transaksi = ?
                WHERE id = ?
                """, (tanggal, nomor_nota.strip(), kategori.strip(), float(nominal or 0), penerima_toko.strip(), keterangan.strip(), lampiran_foto.strip(), kendaraan_id, actual_driver, proyek_id, pengiriman_id, jenis_transaksi, kas_kantor_id))
            else:
                cursor.execute("""
                UPDATE kas_kantor
                SET tanggal = ?, nomor_nota = ?, kategori = ?, nominal = ?, penerima_toko = ?, keterangan = ?, lampiran_foto = ?, kendaraan_id = ?, driver = ?, proyek_id = ?, pengiriman_id = ?
                WHERE id = ?
                """, (tanggal, nomor_nota.strip(), kategori.strip(), float(nominal or 0), penerima_toko.strip(), keterangan.strip(), lampiran_foto.strip(), kendaraan_id, actual_driver, proyek_id, pengiriman_id, kas_kantor_id))
            
            if pengiriman_id:
                cursor.execute("UPDATE pengiriman SET status_bbm = 'Sudah Diisi' WHERE id = ?", (pengiriman_id,))

            conn.commit()
            return cursor.rowcount > 0

    def hapus_kas_kantor(self, kas_kantor_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT pengiriman_id FROM kas_kantor WHERE id = ?", (kas_kantor_id,))
            row_kk = cursor.fetchone()
            if not row_kk:
                return False, "Data transaksi kas kantor tidak ditemukan."
                
            p_id = row_kk[0] if row_kk[0] else None

            if p_id:
                cursor.execute("SELECT COUNT(*) FROM kas_kantor WHERE pengiriman_id = ? AND id != ?", (p_id, kas_kantor_id))
                cnt = cursor.fetchone()[0]
                if cnt == 0:
                    cursor.execute("UPDATE pengiriman SET status_bbm = 'Belum Diisi' WHERE id = ?", (p_id,))

            if mode == "kembalikan_saldo":
                cursor.execute("DELETE FROM kas_kantor WHERE id = ?", (kas_kantor_id,))
                conn.commit()
                return True, "Data transaksi kas kantor berhasil dihapus dan saldo kas kantor telah disesuaikan."
            else:
                cursor.execute("UPDATE kas_kantor SET is_hidden = 1 WHERE id = ?", (kas_kantor_id,))
                conn.commit()
                return True, "Data transaksi kas kantor berhasil dihapus dari daftar (saldo kas kantor tetap terjaga)."

    def get_kas_kantor_list(
        self,
        start_date: Optional[str] = None, 
        end_date: Optional[str] = None, 
        kategori: Optional[str] = None,
        jenis_transaksi: Optional[str] = None,
        search: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        return self.repo.get_kas_kantor_list(start_date, end_date, kategori, jenis_transaksi, search)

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
        return self.repo.get_biaya_kendaraan_list(kendaraan_id, start_date, end_date, kategori, search, driver, proyek_id)

    def get_biaya_kendaraan_by_id(self, biaya_id: int) -> Optional[Dict[str, Any]]:
        return self.repo.get_biaya_kendaraan_by_id(biaya_id)

    def get_all_drivers(self) -> List[str]:
        return self.repo.get_all_drivers()

    def get_rekap_biaya_per_kendaraan(
        self,
        start_date: Optional[str] = None, 
        end_date: Optional[str] = None,
        jenis_kendaraan: Optional[str] = None,
        search: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        return self.repo.get_rekap_biaya_per_kendaraan(start_date, end_date, jenis_kendaraan, search)

    def get_stat_keuangan_kendaraan(self) -> Dict[str, Any]:
        return self.repo.get_stat_keuangan_kendaraan()

    def get_ringkasan_kas_kantor(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, float]:
        return self.repo.get_ringkasan_kas_kantor(start_date, end_date)

    # ==============================================================================
    # PILAR 4: KEUANGAN - GAJI KARYAWAN
    # ==============================================================================

    def catat_gaji_karyawan(
        self,
        tanggal_bayar: str, 
        periode_gaji: str, 
        nama_karyawan: str, 
        nominal_gaji: float, 
        jabatan: str = "", 
        potongan_tunjangan: float = 0.0, 
        metode_bayar: str = "Tunai", 
        keterangan: str = ""
    ) -> int:
        """Mencatat pembayaran gaji karyawan dan otomatis memotong Saldo Kas Plant"""
        total_dibayar = nominal_gaji + potongan_tunjangan
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO gaji_karyawan (
                tanggal_bayar, periode_gaji, nama_karyawan, jabatan, nominal_gaji, 
                potongan_tunjangan, total_dibayar, metode_bayar, keterangan
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (tanggal_bayar, periode_gaji.strip(), nama_karyawan.strip(), jabatan.strip(), nominal_gaji,
                  potongan_tunjangan, total_dibayar, metode_bayar.strip(), keterangan.strip()))
            gaji_id = cursor.lastrowid

            recalculate_master_kas_balances(cursor)
            conn.commit()
            return gaji_id

    def hapus_gaji_karyawan(self, gaji_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT tanggal_bayar, nama_karyawan, jabatan, periode_gaji, total_dibayar, keterangan FROM gaji_karyawan WHERE id = ?", (gaji_id,))
            gj_row = cursor.fetchone()
            if not gj_row:
                return False, "Data pembayaran gaji tidak ditemukan."
            
            if mode == "permanen":
                ket = f"Pengeluaran Gaji Historis ({gj_row['nama_karyawan']} - {gj_row['jabatan'] or 'Karyawan'}) - Periode {gj_row['periode_gaji']}"
                if gj_row["keterangan"]: ket += f" - {gj_row['keterangan']}"
                cursor.execute("""
                INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id, is_hidden)
                VALUES (?, ?, 0, ?, 0, 'Gaji Karyawan', 'manual', NULL, 0)
                """, (gj_row["tanggal_bayar"], ket, float(gj_row["total_dibayar"] or 0)))
                
            cursor.execute("DELETE FROM gaji_karyawan WHERE id = ?", (gaji_id,))
            recalculate_master_kas_balances(cursor)
            conn.commit()
            if mode == "kembalikan_saldo":
                return True, "Data pembayaran gaji karyawan berhasil dihapus dan saldo kas telah disesuaikan."
            return True, "Data pembayaran gaji karyawan berhasil dihapus (saldo kas tetap terpotong)."

    def get_gaji_karyawan_list(self, start_date: Optional[str] = None, end_date: Optional[str] = None, periode: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repo.get_gaji_karyawan_list(start_date, end_date, periode)

    def get_ringkasan_gaji_karyawan(self) -> Dict[str, float]:
        return self.repo.get_ringkasan_gaji_karyawan()

    # ==============================================================================
    # BUKU KAS UTAMA & SALDO KAS TERPADU (SINGLE SOURCE OF TRUTH)
    # ==============================================================================

    def catat_kas_manual(
        self,
        tanggal: str, 
        keterangan: str, 
        masuk: float = 0.0, 
        keluar: float = 0.0, 
        kategori: str = "Modal Awal"
    ) -> int:
        """Mencatat modal awal kas atau kas masuk/keluar khusus lainnya"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id, is_hidden)
            VALUES (?, ?, ?, ?, 0, ?, 'manual', NULL, 0)
            """, (tanggal, keterangan.strip(), masuk, keluar, kategori.strip()))
            k_id = cursor.lastrowid
            recalculate_master_kas_balances(cursor)
            conn.commit()
            return k_id

    def catat_kas(self, tanggal: str, keterangan: str, masuk: float, keluar: float, kategori: str = "Operasional") -> int:
        """Wrapper kompatibilitas catat_kas"""
        return self.catat_kas_manual(tanggal, keterangan, masuk, keluar, kategori)

    def hapus_kas(self, kas_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM saldo_kas WHERE id = ?", (kas_id,))
            row = cursor.fetchone()
            if not row:
                return False, "Data transaksi kas tidak ditemukan."
                
            ref_type = row["referensi_tipe"]
            ref_id = row["referensi_id"]

            if mode == "kembalikan_saldo":
                if ref_type == "proyek_bayar" and ref_id:
                    cursor.execute("DELETE FROM proyek_pembayaran WHERE id = ?", (ref_id,))
                elif ref_type == "semen_bayar" and ref_id:
                    cursor.execute("DELETE FROM pembayaran_semen_cicilan WHERE id = ?", (ref_id,))
                elif ref_type == "kas_kantor" and ref_id:
                    cursor.execute("DELETE FROM kas_kantor WHERE id = ?", (ref_id,))
                elif ref_type == "gaji" and ref_id:
                    cursor.execute("DELETE FROM gaji_karyawan WHERE id = ?", (ref_id,))
                cursor.execute("DELETE FROM saldo_kas WHERE id = ?", (kas_id,))
                recalculate_master_kas_balances(cursor)
                conn.commit()
                return True, "Transaksi kas berhasil dihapus dan seluruh saldo berjalan telah disesuaikan."
            else:
                # Mode permanen: sembunyikan transaksi dari tampilan, sesuaikan sisa piutang/hutang jika terkait data sumber
                if ref_type == "semen_bayar" and ref_id:
                    cursor.execute("SELECT c.*, p.total_harga FROM pembayaran_semen_cicilan c LEFT JOIN pembayaran_semen p ON c.pembayaran_semen_id = p.id WHERE c.id = ?", (ref_id,))
                    c_row = cursor.fetchone()
                    if c_row and c_row["pembayaran_semen_id"]:
                        cursor.execute("UPDATE pembayaran_semen SET total_harga = MAX(0, total_harga - ?) WHERE id = ?", (float(c_row["nominal"] or 0), c_row["pembayaran_semen_id"]))
                    cursor.execute("DELETE FROM pembayaran_semen_cicilan WHERE id = ?", (ref_id,))
                elif ref_type == "proyek_bayar" and ref_id:
                    cursor.execute("SELECT pb.*, p.nama AS proyek_nama FROM proyek_pembayaran pb JOIN proyek p ON pb.proyek_id = p.id WHERE pb.id = ?", (ref_id,))
                    pb_row = cursor.fetchone()
                    if pb_row and pb_row["proyek_id"]:
                        cursor.execute("""
                        INSERT INTO proyek_piutang (proyek_id, tanggal, total_tagihan, keterangan)
                        VALUES (?, ?, ?, ?)
                        """, (pb_row["proyek_id"], pb_row["tanggal"], -float(pb_row["nominal"] or 0), f"Penyesuaian Penghapusan Dokumen Pembayaran ({pb_row['metode'] or '-'})"))
                    cursor.execute("DELETE FROM proyek_pembayaran WHERE id = ?", (ref_id,))
                elif ref_type == "gaji" and ref_id:
                    cursor.execute("DELETE FROM gaji_karyawan WHERE id = ?", (ref_id,))
                    
                cursor.execute("UPDATE saldo_kas SET is_hidden = 1, referensi_tipe = 'manual', referensi_id = NULL WHERE id = ?", (kas_id,))
                recalculate_master_kas_balances(cursor)
                conn.commit()
                return True, "Transaksi kas berhasil dihapus dari daftar (saldo kas tetap terjaga)."

    def get_saldo_kas(self, start_date: Optional[str] = None, end_date: Optional[str] = None, search: Optional[str] = None, kategori: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repo.get_saldo_kas(start_date, end_date, search, kategori)

    def get_ringkasan_kas(self, start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, float]:
        return self.repo.get_ringkasan_kas(start_date, end_date)
