from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
from infrastructure.database.connection import get_connection
from infrastructure.database.repositories.produksi_repository import ProduksiRepository
from application.services.invoice_service import sync_proyek_status_from_cursor
from application.services.material_service import MaterialService

class ProduksiService:
    """Service layer untuk proses produksi, pengiriman cor beton, dan alokasi BBM solar armada"""

    def __init__(
        self,
        produksi_repo: Optional[ProduksiRepository] = None,
        material_service: Optional[MaterialService] = None
    ):
        self.repo = produksi_repo or ProduksiRepository()
        self.material_service = material_service or MaterialService()

    def preview_kebutuhan_material(self, mutu_beton_id: int, volume_m3: float, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Menghitung kebutuhan material berdasarkan resep x volume,
        serta membandingkannya dengan sisa stok fisik saat ini.
        """
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT 
                r.material_id, m.nama AS material_nama, m.satuan AS material_satuan,
                m.stok_saat_ini, r.jumlah_per_m3, m.harga_beli_terbaru,
                (r.jumlah_per_m3 * ?) AS kebutuhan,
                ((m.stok_saat_ini - (r.jumlah_per_m3 * ?)) >= 0) AS cukup,
                (r.jumlah_per_m3 * ? * m.harga_beli_terbaru) AS subtotal_hpp
            FROM mutu_beton_resep r
            JOIN material m ON r.material_id = m.id
            WHERE r.mutu_beton_id = ?
            ORDER BY m.nama ASC
            """, (volume_m3, volume_m3, volume_m3, mutu_beton_id))
            return [dict(row) for row in cursor.fetchall()]

    def simpan_pengiriman(
        self,
        tanggal: str, 
        mutu_beton_id: int, 
        volume_m3: float, 
        proyek_id: int, 
        tujuan_pengiriman: str = "", 
        no_surat_jalan: str = "", 
        no_plat_truk: str = "",
        driver: str = "", 
        catatan: str = "", 
        harga_jual_kustom: Optional[float] = None,
        user_id: Optional[int] = None, 
        hide_harga_sj: int = 0,
        kendaraan_id: Optional[int] = None,
        invoice_id: Optional[int] = None
    ) -> Tuple[bool, str, Optional[int]]:
        """
        PRODUKSI KIRIM (REALISASI PENGIRIMAN):
        1. Hitung kebutuhan material = resep * volume
        2. Hitung Snapshot HPP & Pendapatan
        3. Simpan ke pengiriman & pengiriman_detail
        4. POTONG STOK MATERIAL FISIK sesuai volume kirim
        5. Jika ada invoice_id:
           - Tambahkan volume_terkirim pada Invoice
           - Hitung ulang sisa_volume = volume_total - volume_terkirim
           - Jika sisa_volume = 0 -> Status Invoice otomatis 'Selesai'
           - Sinkronkan status proyek otomatis ('selesai' jika semua invoice selesai)
           - TIDAK membuat piutang duplikat (karena piutang sudah dicatat saat Invoice dibuat)
        6. Jika tanpa invoice_id (mode langsung):
           - Catat piutang langsung di proyek_piutang
        """
        with get_connection() as conn:
            cursor = conn.cursor()
            
            # Ambil info mutu beton & resep
            cursor.execute("SELECT kode, nama, harga_jual_per_m3, biaya_operasional_per_m3 FROM mutu_beton WHERE id = ?", (mutu_beton_id,))
            mutu_row = cursor.fetchone()
            if not mutu_row:
                return False, "Mutu beton tidak ditemukan.", None

            cursor.execute("""
            SELECT r.material_id, r.jumlah_per_m3, m.nama, m.satuan, m.stok_saat_ini, m.harga_beli_terbaru
            FROM mutu_beton_resep r
            JOIN material m ON r.material_id = m.id
            WHERE r.mutu_beton_id = ?
            """, (mutu_beton_id,))
            resep_list = cursor.fetchall()
            
            if not resep_list:
                return False, "Mutu beton ini belum memiliki komposisi resep material! Silakan atur di Master Data -> Mutu Beton.", None

            # Hitung HPP
            biaya_ops = float(mutu_row["biaya_operasional_per_m3"] or 0)
            hpp_material_unit = 0.0
            for r in resep_list:
                hpp_material_unit += (float(r["jumlah_per_m3"] or 0) * float(r["harga_beli_terbaru"] or 0))
            
            hpp_per_m3 = hpp_material_unit + biaya_ops
            total_hpp = hpp_per_m3 * volume_m3

            # Harga Jual
            harga_jual = float(harga_jual_kustom) if (harga_jual_kustom and harga_jual_kustom > 0) else float(mutu_row["harga_jual_per_m3"] or 850000.0)
            total_pendapatan = harga_jual * volume_m3
            margin_laba_rp = total_pendapatan - total_hpp
            margin_laba_persen = (margin_laba_rp / total_pendapatan * 100.0) if total_pendapatan > 0 else 0.0

            # Generate No Surat Jalan jika belum diisi manual
            if not no_surat_jalan or not no_surat_jalan.strip():
                today_str = tanggal.replace("-", "")
                cursor.execute("SELECT COUNT(*) FROM pengiriman WHERE tanggal = ?", (tanggal,))
                count_today = cursor.fetchone()[0] + 1
                no_surat_jalan = f"SJ-{today_str}-{count_today:03d}"

            # Otomatis cari kendaraan_id jika belum diisi tapi nomor plat ada
            if not kendaraan_id and no_plat_truk and no_plat_truk.strip():
                cursor.execute("SELECT id FROM kendaraan WHERE UPPER(no_plat) = ?", (no_plat_truk.strip().upper(),))
                k_row = cursor.fetchone()
                if k_row:
                    kendaraan_id = k_row[0]

            # 1. Insert Pengiriman
            cursor.execute("""
            INSERT INTO pengiriman (
                no_surat_jalan, tanggal, mutu_beton_id, volume_m3, proyek_id, tujuan_pengiriman, 
                no_plat_truk, driver, hpp_per_m3, total_hpp, harga_jual_per_m3, total_pendapatan, 
                margin_laba_rp, margin_laba_persen, catatan, hide_harga_sj, kendaraan_id, invoice_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (no_surat_jalan, tanggal, mutu_beton_id, volume_m3, proyek_id, tujuan_pengiriman.strip(), 
                  no_plat_truk.strip(), driver.strip(), hpp_per_m3, total_hpp, harga_jual, total_pendapatan, 
                  margin_laba_rp, margin_laba_persen, catatan.strip(), int(hide_harga_sj or 0), kendaraan_id, invoice_id))
            pengiriman_id = cursor.lastrowid

            # 2. Insert Pengiriman Detail & POTONG STOK MATERIAL FISIK
            for item in resep_list:
                mat_id = item["material_id"]
                qty_terpakai = float(item["jumlah_per_m3"]) * volume_m3
                
                cursor.execute("""
                INSERT INTO pengiriman_detail (pengiriman_id, material_id, jumlah_terpakai)
                VALUES (?, ?, ?)
                """, (pengiriman_id, mat_id, qty_terpakai))
                
                # Potong stok material fisik saat Produksi Kirim dilakukan
                cursor.execute("""
                UPDATE material SET stok_saat_ini = stok_saat_ini - ? WHERE id = ?
                """, (qty_terpakai, mat_id))

            # 3. Integrasi Invoice & Status Otomatis:
            if invoice_id:
                cursor.execute("""
                UPDATE invoice 
                SET volume_terkirim = volume_terkirim + ?,
                    sisa_volume = MAX(0.0, volume_total - (volume_terkirim + ?)),
                    status = CASE WHEN (volume_total - (volume_terkirim + ?)) <= 0.001 THEN 'Selesai' ELSE 'Berjalan' END
                WHERE id = ?
                """, (volume_m3, volume_m3, volume_m3, invoice_id))
                
                sync_proyek_status_from_cursor(cursor, proyek_id)
            else:
                cursor.execute("""
                INSERT INTO proyek_piutang (
                    proyek_id, pengiriman_id, tanggal, no_surat_jalan, mutu_beton_kode, volume_m3, 
                    harga_satuan_m3, total_tagihan, keterangan
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (proyek_id, pengiriman_id, tanggal, no_surat_jalan, mutu_row["kode"], volume_m3, 
                      harga_jual, total_pendapatan, f"Pengecoran {mutu_row['kode']} ({volume_m3} m³) - {tujuan_pengiriman.strip() or 'Site'}"))

            # 4. Otomatis Sinkronkan Status Armada Kendaraan ke 'operasional'
            if kendaraan_id or (no_plat_truk and no_plat_truk.strip()):
                try:
                    cursor.execute("SELECT nama FROM proyek WHERE id = ?", (proyek_id,))
                    pr_row = cursor.fetchone()
                    pr_nama = pr_row["nama"] if pr_row else "Proyek"
                    ket_op = f"Kirim {mutu_row['kode']} ({volume_m3} m³) ke {pr_nama} - Driver: {driver.strip() if driver else '-'} (SJ: {no_surat_jalan})"
                    
                    if kendaraan_id:
                        cursor.execute("""
                        UPDATE kendaraan 
                        SET status = 'operasional', keterangan_operasional = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                        """, (ket_op, kendaraan_id))
                    elif no_plat_truk and no_plat_truk.strip():
                        plat_clean = no_plat_truk.strip().upper()
                        cursor.execute("""
                        UPDATE kendaraan 
                        SET status = 'operasional', keterangan_operasional = ?, updated_at = CURRENT_TIMESTAMP
                        WHERE UPPER(no_plat) = ?
                        """, (ket_op, plat_clean))
                except Exception:
                    pass

            conn.commit()
            return True, "Produksi Kirim berhasil dicatat & stok material telah dipotong!", pengiriman_id

    def hapus_pengiriman(self, pengiriman_id: int, user_id: Optional[int] = None) -> Tuple[bool, str]:
        """Batalkan pengiriman: kembalikan stok material fisik, sesuaikan sisa volume invoice, dan status proyek"""
        with get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("SELECT material_id, jumlah_terpakai FROM pengiriman_detail WHERE pengiriman_id = ?", (pengiriman_id,))
            details = cursor.fetchall()
            
            if not details:
                return False, "Data pengiriman tidak ditemukan."

            cursor.execute("SELECT no_plat_truk, kendaraan_id, invoice_id, proyek_id, volume_m3 FROM pengiriman WHERE id = ?", (pengiriman_id,))
            p_ship = cursor.fetchone()
            plat_to_standby = p_ship["no_plat_truk"] if (p_ship and p_ship["no_plat_truk"]) else None
            k_id_to_standby = p_ship["kendaraan_id"] if (p_ship and p_ship["kendaraan_id"]) else None
            inv_id = p_ship["invoice_id"] if p_ship else None
            pr_id = p_ship["proyek_id"] if p_ship else None
            vol_ship = float(p_ship["volume_m3"] or 0) if p_ship else 0.0

            # Kembalikan stok material fisik
            for row in details:
                cursor.execute("UPDATE material SET stok_saat_ini = stok_saat_ini + ? WHERE id = ?", (row["jumlah_terpakai"], row["material_id"]))
                
            cursor.execute("DELETE FROM pengiriman_detail WHERE pengiriman_id = ?", (pengiriman_id,))
            cursor.execute("DELETE FROM proyek_piutang WHERE pengiriman_id = ?", (pengiriman_id,))
            cursor.execute("UPDATE kas_kantor SET pengiriman_id = NULL WHERE pengiriman_id = ?", (pengiriman_id,))
            cursor.execute("DELETE FROM pengiriman WHERE id = ?", (pengiriman_id,))
            
            # Jika terkait invoice, sesuaikan volume_terkirim dan sisa_volume
            if inv_id:
                cursor.execute("""
                UPDATE invoice 
                SET volume_terkirim = MAX(0.0, volume_terkirim - ?),
                    sisa_volume = MIN(volume_total, volume_total - MAX(0.0, volume_terkirim - ?)),
                    status = CASE WHEN (volume_total - MAX(0.0, volume_terkirim - ?)) <= 0.001 THEN 'Selesai' ELSE 'Berjalan' END
                WHERE id = ?
                """, (vol_ship, vol_ship, vol_ship, inv_id))
                
                if pr_id:
                    sync_proyek_status_from_cursor(cursor, pr_id)

            # Kembalikan status armada terkait ke 'tersedia' jika saat ini berstatus operasional
            try:
                if k_id_to_standby:
                    cursor.execute("""
                    UPDATE kendaraan 
                    SET status = 'tersedia', keterangan_operasional = 'Standby di Batching Plant', updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND status = 'operasional'
                    """, (k_id_to_standby,))
                elif plat_to_standby and plat_to_standby.strip():
                    cursor.execute("""
                    UPDATE kendaraan 
                    SET status = 'tersedia', keterangan_operasional = 'Standby di Batching Plant', updated_at = CURRENT_TIMESTAMP
                    WHERE UPPER(no_plat) = ? AND status = 'operasional'
                    """, (plat_to_standby.strip().upper(),))
            except Exception:
                pass

            conn.commit()
            return True, "Pengiriman berhasil dibatalkan, stok material dikembalikan, dan volume invoice telah disesuaikan."

    def update_pengiriman_trip(
        self,
        pengiriman_id: int,
        tanggal: str,
        no_surat_jalan: str,
        mutu_beton_id: int,
        volume_m3: float,
        no_plat_truk: str = "",
        driver: str = "",
        catatan: str = "",
        user_id: Optional[int] = None
    ) -> Tuple[bool, str]:
        """Edit data trip pengiriman yang salah input dan sesuaikan stok material serta sisa volume invoice otomatis"""
        with get_connection() as conn:
            cursor = conn.cursor()

            # 1. Cek data pengiriman lama
            cursor.execute("""
            SELECT id, proyek_id, mutu_beton_id, volume_m3, invoice_id, kendaraan_id, no_plat_truk 
            FROM pengiriman WHERE id = ?
            """, (pengiriman_id,))
            old_p = cursor.fetchone()
            if not old_p:
                return False, "Data pengiriman tidak ditemukan."

            proyek_id = old_p["proyek_id"]
            inv_id = old_p["invoice_id"]

            # 2. Kembalikan stok material lama
            cursor.execute("SELECT material_id, jumlah_terpakai FROM pengiriman_detail WHERE pengiriman_id = ?", (pengiriman_id,))
            old_details = cursor.fetchall()
            for row in old_details:
                cursor.execute("UPDATE material SET stok_saat_ini = stok_saat_ini + ? WHERE id = ?", (row["jumlah_terpakai"], row["material_id"]))
            cursor.execute("DELETE FROM pengiriman_detail WHERE pengiriman_id = ?", (pengiriman_id,))

            # 3. Ambil data mutu beton baru & resep
            cursor.execute("SELECT * FROM mutu_beton WHERE id = ?", (mutu_beton_id,))
            mutu_row = cursor.fetchone()
            if not mutu_row:
                return False, "Data Mutu Beton yang dipilih tidak valid."

            cursor.execute("""
            SELECT r.material_id, r.jumlah_per_m3, m.harga_beli_terbaru, m.nama as material_nama, m.satuan as material_satuan
            FROM mutu_beton_resep r
            JOIN material m ON r.material_id = m.id
            WHERE r.mutu_beton_id = ?
            """, (mutu_beton_id,))
            resep_list = cursor.fetchall()
            if not resep_list:
                return False, "Mutu beton ini belum memiliki komposisi resep material!"

            # 4. Hitung HPP dan pendapatan baru
            biaya_ops = float(mutu_row["biaya_operasional_per_m3"] or 0)
            hpp_material_unit = sum(float(r["jumlah_per_m3"] or 0) * float(r["harga_beli_terbaru"] or 0) for r in resep_list)
            hpp_per_m3 = hpp_material_unit + biaya_ops
            total_hpp = hpp_per_m3 * volume_m3

            harga_jual = float(mutu_row["harga_jual_per_m3"] or 850000.0)
            total_pendapatan = harga_jual * volume_m3
            margin_laba_rp = total_pendapatan - total_hpp
            margin_laba_persen = (margin_laba_rp / total_pendapatan * 100.0) if total_pendapatan > 0 else 0.0

            # 5. Potong stok material baru & simpan pengiriman_detail baru
            for item in resep_list:
                mat_id = item["material_id"]
                qty_terpakai = float(item["jumlah_per_m3"]) * volume_m3
                cursor.execute("""
                INSERT INTO pengiriman_detail (pengiriman_id, material_id, jumlah_terpakai)
                VALUES (?, ?, ?)
                """, (pengiriman_id, mat_id, qty_terpakai))
                cursor.execute("""
                UPDATE material SET stok_saat_ini = stok_saat_ini - ? WHERE id = ?
                """, (qty_terpakai, mat_id))

            # 6. Cek kendaraan_id
            kendaraan_id = old_p["kendaraan_id"]
            if no_plat_truk and no_plat_truk.strip():
                cursor.execute("SELECT id FROM kendaraan WHERE UPPER(no_plat) = ?", (no_plat_truk.strip().upper(),))
                k_row = cursor.fetchone()
                if k_row:
                    kendaraan_id = k_row[0]

            # 7. Update tabel pengiriman
            cursor.execute("""
            UPDATE pengiriman 
            SET tanggal = ?, no_surat_jalan = ?, mutu_beton_id = ?, volume_m3 = ?, 
                no_plat_truk = ?, driver = ?, hpp_per_m3 = ?, total_hpp = ?, 
                harga_jual_per_m3 = ?, total_pendapatan = ?, margin_laba_rp = ?, 
                margin_laba_persen = ?, catatan = ?, kendaraan_id = ?
            WHERE id = ?
            """, (tanggal, no_surat_jalan.strip(), mutu_beton_id, volume_m3,
                  no_plat_truk.strip(), driver.strip(), hpp_per_m3, total_hpp,
                  harga_jual, total_pendapatan, margin_laba_rp,
                  margin_laba_persen, catatan.strip(), kendaraan_id, pengiriman_id))

            # 8. Update piutang proyek jika tidak terkait invoice
            if not inv_id:
                ket_piutang = f"Pengecoran {mutu_row['kode']} ({volume_m3:,.2f} m³)"
                if catatan and catatan.strip():
                    ket_piutang += f" - {catatan.strip()}"
                cursor.execute("""
                UPDATE proyek_piutang
                SET tanggal = ?, no_surat_jalan = ?, mutu_beton_kode = ?, volume_m3 = ?,
                    harga_satuan_m3 = ?, total_tagihan = ?, keterangan = ?
                WHERE pengiriman_id = ?
                """, (tanggal, no_surat_jalan.strip(), mutu_row["kode"], volume_m3,
                      harga_jual, total_pendapatan, ket_piutang, pengiriman_id))

            # 9. Update sisa volume invoice jika terhubung
            if inv_id:
                cursor.execute("SELECT COALESCE(SUM(volume_m3), 0.0) FROM pengiriman WHERE invoice_id = ?", (inv_id,))
                tot_terkirim = float(cursor.fetchone()[0])
                cursor.execute("""
                UPDATE invoice
                SET volume_terkirim = ?,
                    sisa_volume = MAX(0.0, volume_total - ?),
                    status = CASE WHEN (volume_total - ?) <= 0.001 THEN 'Selesai' ELSE 'Berjalan' END
                WHERE id = ?
                """, (tot_terkirim, tot_terkirim, tot_terkirim, inv_id))

            if proyek_id:
                sync_proyek_status_from_cursor(cursor, proyek_id)

            conn.commit()
            return True, "Data pengiriman trip berhasil diperbarui & stok material telah disesuaikan!"

    def get_riwayat_pengiriman(
        self,
        start_date: Optional[str] = None, 
        end_date: Optional[str] = None, 
        proyek_id: Optional[int] = None, 
        mutu_id: Optional[int] = None,
        search: Optional[str] = None,
        status_bbm: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        return self.repo.get_riwayat_pengiriman(start_date, end_date, proyek_id, mutu_id, search, status_bbm)

    def get_riwayat_pengiriman_grouped(
        self,
        start_date: Optional[str] = None, 
        end_date: Optional[str] = None, 
        proyek_id: Optional[int] = None, 
        mutu_id: Optional[int] = None,
        search: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        return self.repo.get_riwayat_pengiriman_grouped(start_date, end_date, proyek_id, mutu_id, search)

    def hapus_riwayat_proyek_group(
        self,
        proyek_id: Optional[int] = None, 
        invoice_id: Optional[int] = None, 
        user_id: Optional[int] = None
    ) -> Tuple[bool, str]:
        """
        Menghapus seluruh riwayat pengiriman untuk suatu Proyek / Invoice:
        - Mengembalikan seluruh stok material fisik yang terpakai ke gudang
        - Menghapus transaksi pengiriman & pengiriman_detail
        - Menghapus piutang terkait
        - Mengupdate status proyek dan mengembalikan status armada ke tersedia
        """
        with get_connection() as conn:
            cursor = conn.cursor()
            
            if invoice_id and not proyek_id:
                cursor.execute("SELECT id, no_plat_truk, kendaraan_id, volume_m3 FROM pengiriman WHERE invoice_id = ?", (invoice_id,))
            elif proyek_id:
                cursor.execute("SELECT id, no_plat_truk, kendaraan_id, volume_m3 FROM pengiriman WHERE proyek_id = ?", (proyek_id,))
            else:
                return False, "Parameter proyek atau invoice tidak valid."
                
            shipments = cursor.fetchall()
            
            for sh in shipments:
                pid = sh["id"]
                
                cursor.execute("SELECT material_id, jumlah_terpakai FROM pengiriman_detail WHERE pengiriman_id = ?", (pid,))
                details = cursor.fetchall()
                for d in details:
                    cursor.execute("UPDATE material SET stok_saat_ini = stok_saat_ini + ? WHERE id = ?", (d["jumlah_terpakai"], d["material_id"]))
                    
                cursor.execute("DELETE FROM pengiriman_detail WHERE pengiriman_id = ?", (pid,))
                cursor.execute("DELETE FROM proyek_piutang WHERE pengiriman_id = ?", (pid,))
                cursor.execute("UPDATE kas_kantor SET pengiriman_id = NULL WHERE pengiriman_id = ?", (pid,))
                cursor.execute("DELETE FROM pengiriman WHERE id = ?", (pid,))
                
                try:
                    if sh["kendaraan_id"]:
                        cursor.execute("UPDATE kendaraan SET status = 'tersedia', keterangan_operasional = 'Standby' WHERE id = ? AND status = 'operasional'", (sh["kendaraan_id"],))
                    elif sh["no_plat_truk"] and str(sh["no_plat_truk"]).strip():
                        cursor.execute("UPDATE kendaraan SET status = 'tersedia', keterangan_operasional = 'Standby' WHERE UPPER(no_plat) = ? AND status = 'operasional'", (str(sh["no_plat_truk"]).strip().upper(),))
                except Exception:
                    pass

            if invoice_id and not proyek_id:
                cursor.execute("DELETE FROM proyek_piutang WHERE invoice_id = ?", (invoice_id,))
                cursor.execute("DELETE FROM invoice WHERE id = ?", (invoice_id,))

            if proyek_id:
                cursor.execute("DELETE FROM proyek_piutang WHERE invoice_id IN (SELECT id FROM invoice WHERE proyek_id = ?)", (proyek_id,))
                cursor.execute("DELETE FROM invoice WHERE proyek_id = ?", (proyek_id,))
                cursor.execute("DELETE FROM proyek_piutang WHERE proyek_id = ?", (proyek_id,))
                sync_proyek_status_from_cursor(cursor, proyek_id)

            conn.commit()
            return True, f"Riwayat pengiriman proyek ({len(shipments)} trip) berhasil dibatalkan dan stok material telah dikembalikan."

    def get_pengiriman_detail_by_id(self, pengiriman_id: int) -> List[Dict[str, Any]]:
        return self.repo.get_details_by_id(pengiriman_id)

    def get_pending_bbm(self, kendaraan_id: Optional[int] = None, no_plat: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repo.get_pending_bbm(kendaraan_id, no_plat)

    def get_biaya_by_pengiriman_id(self, pengiriman_id: int) -> Optional[Dict[str, Any]]:
        return self.repo.get_biaya_by_pengiriman_id(pengiriman_id)

    def update_status_bbm_pengiriman(self, pengiriman_id: int, status_bbm: str, solar_liter: float = 0.0) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE pengiriman SET status_bbm = ?, solar_liter = ? WHERE id = ?", (status_bbm, float(solar_liter or 0), pengiriman_id))
            conn.commit()
            return cursor.rowcount > 0

    def catat_bbm_solar_pengiriman(
        self,
        pengiriman_id: int, 
        solar_liter: float, 
        tanggal: Optional[str] = None, 
        keterangan: Optional[str] = None, 
        user_id: Optional[int] = None
    ) -> Tuple[bool, str]:
        """
        Mencatat pengeluaran BBM Solar (Liter) untuk pengiriman truk mixer dari stok PT.
        Memotong stok material Solar di PT secara otomatis tanpa memotong saldo kas tunai.
        """
        if solar_liter < 0:
            return False, "Jumlah liter solar tidak boleh bernilai negatif."
            
        mat_solar = self.material_service.get_solar_material()
        if not mat_solar:
            return False, "Master data material Solar (MAT-SLR) tidak ditemukan dalam sistem."
            
        solar_id = mat_solar["id"]
        solar_satuan = mat_solar.get("satuan") or "liter"
        
        with get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("SELECT * FROM pengiriman WHERE id = ?", (pengiriman_id,))
            p_row = cursor.fetchone()
            if not p_row:
                return False, "Data pengiriman tidak ditemukan."
                
            prev_solar_liter = float(p_row["solar_liter"] or 0)
            delta_liter = float(solar_liter) - prev_solar_liter
            
            cursor.execute("UPDATE material SET stok_saat_ini = stok_saat_ini - ? WHERE id = ?", (delta_liter, solar_id))
            
            cursor.execute("SELECT id FROM pengiriman_detail WHERE pengiriman_id = ? AND material_id = ?", (pengiriman_id, solar_id))
            det_row = cursor.fetchone()
            
            if solar_liter > 0:
                if det_row:
                    cursor.execute("UPDATE pengiriman_detail SET jumlah_terpakai = ? WHERE id = ?", (solar_liter, det_row[0]))
                else:
                    cursor.execute("INSERT INTO pengiriman_detail (pengiriman_id, material_id, jumlah_terpakai) VALUES (?, ?, ?)", (pengiriman_id, solar_id, solar_liter))
            else:
                if det_row:
                    cursor.execute("DELETE FROM pengiriman_detail WHERE id = ?", (det_row[0],))
                    
            if user_id:
                cursor.execute("""
                UPDATE user_material_stok 
                SET stok_saat_ini = MAX(0, stok_saat_ini - ?), updated_at = CURRENT_TIMESTAMP
                WHERE user_id = ? AND material_id = ?
                """, (delta_liter, user_id, solar_id))
                
                cursor.execute("""
                INSERT INTO user_stok_log (user_id, material_id, tipe, jumlah, referensi_id, keterangan)
                VALUES (?, ?, 'keluar_individual', ?, ?, ?)
                """, (user_id, solar_id, delta_liter, pengiriman_id, f"BBM Solar Pengiriman {p_row['no_surat_jalan']} ({solar_liter:g} L)"))
                
            st_bbm = "Sudah Diisi" if solar_liter > 0 else "Tangki Cukup"
            cursor.execute("UPDATE pengiriman SET solar_liter = ?, status_bbm = ? WHERE id = ?", (solar_liter, st_bbm, pengiriman_id))
            cursor.execute("UPDATE kas_kantor SET pengiriman_id = NULL WHERE pengiriman_id = ?", (pengiriman_id,))
            
            conn.commit()
            if solar_liter > 0:
                return True, f"BBM Solar sebanyak {solar_liter:g} {solar_satuan} berhasil dicatat! Stok Solar PT telah berkurang."
            else:
                return True, "Status BBM berhasil diubah menjadi 'Tangki Cukup' (tanpa pengurangan stok)."

    def set_bbm_tangki_cukup(self, pengiriman_id: int, user_id: Optional[int] = None) -> Tuple[bool, str]:
        return self.catat_bbm_solar_pengiriman(pengiriman_id=pengiriman_id, solar_liter=0.0, user_id=user_id)

    def catat_pengeluaran_bbm_keseluruhan(
        self,
        tanggal: str, 
        liter: float = 0.0, 
        keterangan: str = "",
        nominal: float = 0.0, 
        harga_per_liter: float = 0.0,
        kendaraan_id = None, 
        no_plat: str = "",
        user_id = None
    ) -> Tuple[bool, str, Optional[int]]:
        """
        Mencatat pengeluaran/pemakaian BBM Solar:
        - Input: Tanggal, Jumlah Liter, dan Keperluan (keterangan).
        - LANGSUNG MEMOTONG STOK MATERIAL FISIK SOLAR di gudang/tangki.
        """
        clean_liter = float(liter or 0)
        if clean_liter <= 0:
            return False, "Jumlah pengeluaran Solar (liter) harus lebih besar dari 0 Liter!", None

        clean_tgl = str(tanggal).strip()[:10]
        clean_ket = str(keterangan or "").strip()
        if not clean_ket:
            clean_ket = "Operasional Plant / Armada"

        with get_connection() as conn:
            cursor = conn.cursor()
            
            cursor.execute("SELECT id, nama, stok_saat_ini FROM material WHERE kode = 'MAT-SLR' OR LOWER(nama) LIKE '%solar%' OR LOWER(nama) LIKE '%bbm%' LIMIT 1")
            mat_row = cursor.fetchone()
            if not mat_row:
                cursor.execute("""
                INSERT INTO material (kode, nama, satuan, stok_saat_ini, stok_minimum, harga_beli_terbaru, keterangan)
                VALUES ('MAT-SLR', 'Solar', 'liter', 0, 500, 14500.0, 'Bahan bakar operasional genset/loader/mixer')
                """)
                mat_id = cursor.lastrowid
                stok_awal = 0.0
            else:
                mat_id = mat_row["id"]
                stok_awal = float(mat_row["stok_saat_ini"] or 0)

            cursor.execute("""
            INSERT INTO material_pembuangan (material_id, tanggal, jumlah, satuan, alasan, petugas, user_id)
            VALUES (?, ?, ?, 'liter', ?, 'Admin Operasional', ?)
            """, (mat_id, clean_tgl, clean_liter, clean_ket, user_id))
            pembuangan_id = cursor.lastrowid

            cursor.execute("UPDATE material SET stok_saat_ini = stok_saat_ini - ? WHERE id = ?", (clean_liter, mat_id))

            sisa_solar = stok_awal - clean_liter
            conn.commit()
            return True, f"Pengeluaran Solar sebesar {clean_liter:,.1f} Liter berhasil dicatat!\nStok fisik Solar telah dipotong (Sisa: {sisa_solar:,.1f} Liter).", pembuangan_id
