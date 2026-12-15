from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
from infrastructure.database.connection import get_connection
from infrastructure.database.repositories.invoice_repository import InvoiceRepository

def sync_proyek_status_from_cursor(cursor, proyek_id: int):
    """Sinkronkan status proyek ('selesai' vs 'aktif') berdasarkan sisa volume invoice"""
    try:
        cursor.execute("SELECT COUNT(*), COALESCE(SUM(sisa_volume), 0) FROM invoice WHERE proyek_id = ? AND status != 'Batal'", (proyek_id,))
        inv_stat = cursor.fetchone()
        if inv_stat and inv_stat[0] > 0:
            sisa_total = float(inv_stat[1] or 0)
            new_status = "selesai" if sisa_total <= 0.001 else "aktif"
            cursor.execute("UPDATE proyek SET status = ? WHERE id = ?", (new_status, proyek_id))
    except Exception:
        pass


class InvoiceService:
    """Service layer untuk manajemen invoice kontrak proyek"""

    def __init__(self, invoice_repo: Optional[InvoiceRepository] = None):
        self.repo = invoice_repo or InvoiceRepository()

    def generate_next_invoice_no(self, tanggal: Optional[str] = None) -> str:
        """Generate nomor invoice otomatis dengan format INV-YYYYMMDD-001"""
        if not tanggal:
            tanggal = datetime.now().strftime("%Y-%m-%d")
        clean_tgl = str(tanggal).strip()[:10]
        tgl_code = clean_tgl.replace("-", "")
        prefix = f"INV-{tgl_code}-%"
        cnt = self.repo.get_count_by_prefix(prefix) + 1
        return f"INV-{tgl_code}-{cnt:03d}"

    def buat_invoice(
        self,
        no_invoice: str,
        tanggal: str,
        proyek_id: int,
        mutu_beton_id: int,
        volume_total: float,
        harga_per_m3: float,
        keterangan: str = "",
        user_id: Optional[int] = None
    ) -> Tuple[bool, str, Optional[int]]:
        """
        1. Buat Invoice Kontrak Proyek baru (Acuan total volume target pengiriman).
        2. Saat invoice disetujui (OK): Otomatis masuk ke Piutang Proyek (total_tagihan = volume_total * harga_per_m3).
        3. PENTING: STOK MATERIAL BELUM BERKURANG pada tahap ini.
        4. Sisa volume kirim diatur sama dengan volume_total.
        5. Status proyek dipastikan aktif/berjalan.
        """
        if not no_invoice or not str(no_invoice).strip():
            return False, "Nomor Invoice wajib diisi.", None
        if not proyek_id:
            return False, "Silakan pilih Proyek Tujuan.", None
        if not mutu_beton_id:
            return False, "Silakan pilih Mutu Beton.", None
        if volume_total <= 0:
            return False, "Volume total kontrak invoice harus lebih besar dari 0 m³.", None
        if harga_per_m3 <= 0:
            return False, "Harga per m³ harus lebih besar dari Rp 0.", None

        clean_no = str(no_invoice).strip()
        clean_tgl = str(tanggal).strip()[:10]
        total_nilai = float(volume_total) * float(harga_per_m3)
        clean_ket = str(keterangan or "").strip()

        with get_connection() as conn:
            cursor = conn.cursor()

            # Cek apakah no_invoice sudah ada
            cursor.execute("SELECT id FROM invoice WHERE UPPER(no_invoice) = ?", (clean_no.upper(),))
            if cursor.fetchone():
                return False, f"Nomor Invoice '{clean_no}' sudah terdaftar. Silakan gunakan nomor invoice lain.", None

            # Ambil info mutu beton & proyek
            cursor.execute("SELECT kode, nama FROM mutu_beton WHERE id = ?", (mutu_beton_id,))
            m_row = cursor.fetchone()
            m_kode = m_row["kode"] if m_row else "BETON"

            cursor.execute("SELECT nama, lokasi FROM proyek WHERE id = ?", (proyek_id,))
            p_row = cursor.fetchone()
            p_nama = p_row["nama"] if p_row else "Proyek"

            # 1. Catat Piutang Proyek di modul Keuangan (Hanya mencatat piutang, TANPA potong stok)
            ket_piutang = f"Invoice {clean_no} - Kontrak Mutu {m_kode} ({volume_total:,.2f} m³)"
            if clean_ket:
                ket_piutang += f" - {clean_ket}"

            cursor.execute("""
            INSERT INTO proyek_piutang (
                proyek_id, tanggal, no_surat_jalan, mutu_beton_kode, volume_m3, 
                harga_satuan_m3, total_tagihan, keterangan
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (proyek_id, clean_tgl, clean_no, m_kode, volume_total, harga_per_m3, total_nilai, ket_piutang))
            piutang_id = cursor.lastrowid

            # 2. Insert Data Invoice
            cursor.execute("""
            INSERT INTO invoice (
                no_invoice, tanggal, proyek_id, mutu_beton_id, volume_total, 
                volume_terkirim, sisa_volume, harga_per_m3, total_nilai, 
                status, keterangan, piutang_id
            )
            VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, 'Berjalan', ?, ?)
            """, (clean_no, clean_tgl, proyek_id, mutu_beton_id, volume_total, volume_total, harga_per_m3, total_nilai, clean_ket, piutang_id))
            invoice_id = cursor.lastrowid

            # Hubungkan invoice_id ke entri piutang
            cursor.execute("UPDATE proyek_piutang SET invoice_id = ? WHERE id = ?", (invoice_id, piutang_id))

            # 3. Pastikan status proyek menjadi 'aktif'
            cursor.execute("UPDATE proyek SET status = 'aktif' WHERE id = ?", (proyek_id,))

            conn.commit()
            return True, f"Invoice '{clean_no}' ({p_nama}) berhasil disetujui & masuk ke Piutang Proyek!\nVolume Kontrak: {volume_total:,.2f} m³\nStok material belum dipotong sampai Produksi Kirim dilakukan.", invoice_id

    def get_active_invoices(self, proyek_id: Optional[int] = None) -> List[Dict[str, Any]]:
        return self.repo.get_active_invoices(proyek_id)

    def get_all_invoices(self, proyek_id: Optional[int] = None, status: Optional[str] = None, search: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repo.get_all(proyek_id, status, search)

    def get_invoice_by_id(self, invoice_id: int) -> Optional[Dict[str, Any]]:
        return self.repo.get_by_id(invoice_id)

    def update_total_volume_invoice(
        self,
        proyek_id: Optional[int] = None, 
        invoice_id: Optional[int] = None, 
        new_volume: float = 0.0, 
        keterangan: str = "",
        user_id: Optional[int] = None
    ) -> Tuple[bool, str, Optional[int]]:
        """
        Memperbarui total volume invoice (kontrak) untuk suatu invoice atau proyek.
        Menangani kasus penyesuaian volume kontrak / over-volume lapangan.
        """
        try:
            new_vol = float(new_volume)
        except (ValueError, TypeError):
            return False, "Nilai volume baru tidak valid.", None

        if new_vol <= 0:
            return False, "Total volume invoice harus lebih besar dari 0 m³.", None

        clean_ket = str(keterangan or "").strip()

        with get_connection() as conn:
            cursor = conn.cursor()

            # 1. Tentukan target invoice_id dan proyek_id
            target_inv = None
            if invoice_id:
                cursor.execute("SELECT * FROM invoice WHERE id = ?", (invoice_id,))
                row = cursor.fetchone()
                if row:
                    target_inv = dict(row)
                    proyek_id = target_inv["proyek_id"]

            if not target_inv and proyek_id:
                cursor.execute("SELECT * FROM invoice WHERE proyek_id = ? AND status != 'Batal' ORDER BY id DESC LIMIT 1", (proyek_id,))
                row = cursor.fetchone()
                if row:
                    target_inv = dict(row)
                    invoice_id = target_inv["id"]

            # 2. Jika invoice sudah ada: UPDATE data invoice & piutang
            if target_inv:
                inv_id = target_inv["id"]
                p_id = target_inv["proyek_id"]
                m_id = target_inv["mutu_beton_id"]

                # Hitung total yang sudah dikirim untuk proyek / invoice ini
                cursor.execute("""
                SELECT COALESCE(SUM(volume_m3), 0.0) 
                FROM pengiriman 
                WHERE invoice_id = ? OR (invoice_id IS NULL AND proyek_id = ?)
                """, (inv_id, p_id))
                tot_terkirim = float(cursor.fetchone()[0] or 0.0)

                # Pastikan seluruh kiriman proyek tertaut ke invoice ini
                cursor.execute("UPDATE pengiriman SET invoice_id = ? WHERE proyek_id = ? AND (invoice_id IS NULL OR invoice_id = 0)", (inv_id, p_id))

                sisa_vol = max(0.0, new_vol - tot_terkirim)
                harga_m3 = float(target_inv.get("harga_per_m3") or 0.0)
                if harga_m3 <= 0:
                    cursor.execute("SELECT harga_jual_per_m3 FROM mutu_beton WHERE id = ?", (m_id,))
                    m_row = cursor.fetchone()
                    if m_row:
                        harga_m3 = float(m_row["harga_jual_per_m3"] or 0.0)

                new_total_nilai = new_vol * harga_m3
                new_status = "Selesai" if (sisa_vol <= 0.001 and (tot_terkirim > 0 or new_vol > 0)) else "Berjalan"

                # Keterangan audit
                old_ket = target_inv.get("keterangan") or ""
                note = f"Vol diubah dari {float(target_inv.get('volume_total') or 0):.2f} m³ ke {new_vol:.2f} m³"
                if clean_ket:
                    note += f" ({clean_ket})"
                updated_ket = f"{old_ket} | {note}" if old_ket else note

                cursor.execute("""
                UPDATE invoice 
                SET volume_total = ?,
                    volume_terkirim = ?,
                    sisa_volume = ?,
                    total_nilai = ?,
                    status = ?,
                    keterangan = ?
                WHERE id = ?
                """, (new_vol, tot_terkirim, sisa_vol, new_total_nilai, new_status, updated_ket, inv_id))

                # Sinkronkan Proyek Piutang
                cursor.execute("SELECT id FROM proyek_piutang WHERE invoice_id = ?", (inv_id,))
                piutang_rows = cursor.fetchall()
                if piutang_rows:
                    cursor.execute("""
                    UPDATE proyek_piutang 
                    SET volume_m3 = ?, total_tagihan = ?, harga_satuan_m3 = ?
                    WHERE invoice_id = ?
                    """, (new_vol, new_total_nilai, harga_m3, inv_id))
                else:
                    cursor.execute("DELETE FROM proyek_piutang WHERE pengiriman_id IN (SELECT id FROM pengiriman WHERE proyek_id = ?)", (p_id,))
                    cursor.execute("SELECT kode FROM mutu_beton WHERE id = ?", (m_id,))
                    m_code_row = cursor.fetchone()
                    m_code = m_code_row["kode"] if m_code_row else "BETON"
                    tgl_piutang = target_inv.get("tanggal") or datetime.now().strftime("%Y-%m-%d")
                    no_inv = target_inv.get("no_invoice") or f"INV-{inv_id}"
                    cursor.execute("""
                    INSERT INTO proyek_piutang (
                        proyek_id, invoice_id, tanggal, no_surat_jalan, mutu_beton_kode, volume_m3, 
                        harga_satuan_m3, total_tagihan, keterangan
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (p_id, inv_id, tgl_piutang, no_inv, m_code, new_vol, harga_m3, new_total_nilai, f"Invoice {no_inv} - {note}"))

                sync_proyek_status_from_cursor(cursor, p_id)
                conn.commit()
                return True, f"Total volume invoice berhasil diperbarui menjadi {new_vol:.2f} m³!", inv_id

            # 3. Jika proyek belum memiliki invoice sama sekali: BUAT INVOICE BARU
            if not proyek_id:
                return False, "Data proyek tidak ditemukan untuk membuat invoice.", None

            cursor.execute("SELECT * FROM proyek WHERE id = ?", (proyek_id,))
            pr_row = cursor.fetchone()
            if not pr_row:
                return False, "Data proyek tidak ditemukan.", None
            p_nama = pr_row["nama"]

            # Ambil kiriman proyek
            cursor.execute("SELECT * FROM pengiriman WHERE proyek_id = ? ORDER BY tanggal ASC, id ASC", (proyek_id,))
            kiriman = cursor.fetchall()
            tot_terkirim = sum(float(k["volume_m3"] or 0) for k in kiriman)

            if kiriman:
                m_id = kiriman[0]["mutu_beton_id"]
                tgl_inv = str(kiriman[0]["tanggal"] or "")[:10]
                harga_m3 = float(kiriman[0]["harga_jual_per_m3"] or 0.0)
            else:
                cursor.execute("SELECT id, harga_jual_per_m3 FROM mutu_beton LIMIT 1")
                m_first = cursor.fetchone()
                m_id = m_first["id"] if m_first else 1
                harga_m3 = float(m_first["harga_jual_per_m3"] or 0.0) if m_first else 0.0
                tgl_inv = datetime.now().strftime("%Y-%m-%d")

            if not tgl_inv:
                tgl_inv = datetime.now().strftime("%Y-%m-%d")

            if harga_m3 <= 0:
                cursor.execute("SELECT harga_jual_per_m3 FROM mutu_beton WHERE id = ?", (m_id,))
                m_row = cursor.fetchone()
                if m_row:
                    harga_m3 = float(m_row["harga_jual_per_m3"] or 0.0)

            # Generate nomor invoice unik
            no_invoice = self.generate_next_invoice_no(tgl_inv)
            sisa_vol = max(0.0, new_vol - tot_terkirim)
            new_total_nilai = new_vol * harga_m3
            new_status = "Selesai" if (sisa_vol <= 0.001 and (tot_terkirim > 0 or new_vol > 0)) else "Berjalan"
            
            ket_text = f"Dibuat dari penyesuaian volume ({new_vol:.2f} m³)"
            if clean_ket:
                ket_text += f" - {clean_ket}"

            cursor.execute("""
            INSERT INTO invoice (
                no_invoice, tanggal, proyek_id, mutu_beton_id, volume_total, 
                volume_terkirim, sisa_volume, harga_per_m3, total_nilai, 
                status, keterangan
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (no_invoice, tgl_inv, proyek_id, m_id, new_vol, tot_terkirim, sisa_vol, harga_m3, new_total_nilai, new_status, ket_text))
            new_inv_id = cursor.lastrowid

            cursor.execute("UPDATE pengiriman SET invoice_id = ? WHERE proyek_id = ?", (new_inv_id, proyek_id))
            cursor.execute("DELETE FROM proyek_piutang WHERE pengiriman_id IN (SELECT id FROM pengiriman WHERE proyek_id = ?)", (proyek_id,))
            cursor.execute("SELECT kode FROM mutu_beton WHERE id = ?", (m_id,))
            m_code_row = cursor.fetchone()
            m_code = m_code_row["kode"] if m_code_row else "BETON"
            cursor.execute("""
            INSERT INTO proyek_piutang (
                proyek_id, invoice_id, tanggal, no_surat_jalan, mutu_beton_kode, volume_m3, 
                harga_satuan_m3, total_tagihan, keterangan
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (proyek_id, new_inv_id, tgl_inv, no_invoice, m_code, new_vol, harga_m3, new_total_nilai, f"Invoice {no_invoice} - {ket_text}"))

            sync_proyek_status_from_cursor(cursor, proyek_id)
            conn.commit()
            return True, f"Invoice '{no_invoice}' ({p_nama}) berhasil dibuat & disesuaikan dengan volume {new_vol:.2f} m³!", new_inv_id

    def get_rincian_kiriman_proyek_detail(
        self,
        proyek_id: Optional[int] = None, 
        invoice_id: Optional[int] = None, 
        pengiriman_id: Optional[int] = None
    ) -> Dict[str, Any]:
        """Mengambil rincian pengiriman suatu proyek / invoice untuk tampilan popup dialog 'Kiriman'"""
        with get_connection() as conn:
            cursor = conn.cursor()
            
            if pengiriman_id and not (proyek_id or invoice_id):
                cursor.execute("SELECT proyek_id, invoice_id FROM pengiriman WHERE id = ?", (pengiriman_id,))
                p_row = cursor.fetchone()
                if p_row:
                    proyek_id = p_row["proyek_id"]
                    invoice_id = p_row["invoice_id"]

            if invoice_id and not proyek_id:
                cursor.execute("SELECT proyek_id FROM invoice WHERE id = ?", (invoice_id,))
                inv_row = cursor.fetchone()
                if inv_row:
                    proyek_id = inv_row["proyek_id"]

            proyek_info = {}
            if proyek_id:
                cursor.execute("SELECT * FROM proyek WHERE id = ?", (proyek_id,))
                pr_row = cursor.fetchone()
                if pr_row:
                    proyek_info = dict(pr_row)

            invoice_info = {}
            vol_invoice = 0.0
            no_inv = "-"
            latest_inv_id = None

            if invoice_id:
                cursor.execute("SELECT * FROM invoice WHERE id = ?", (invoice_id,))
                inv_row = cursor.fetchone()
                if inv_row:
                    invoice_info = dict(inv_row)
                    vol_invoice = float(invoice_info.get("volume_total") or 0)
                    no_inv = invoice_info.get("no_invoice") or "-"
                    latest_inv_id = invoice_info.get("id")
            elif proyek_id:
                cursor.execute("""
                SELECT 
                    COALESCE(SUM(volume_total), 0) AS total_vol,
                    GROUP_CONCAT(no_invoice) AS all_invoices,
                    MAX(id) AS latest_id
                FROM invoice 
                WHERE proyek_id = ? AND status != 'Batal'
                """, (proyek_id,))
                inv_agg = cursor.fetchone()
                if inv_agg and inv_agg["total_vol"] and float(inv_agg["total_vol"]) > 0:
                    vol_invoice = float(inv_agg["total_vol"])
                    inv_list = [x.strip() for x in str(inv_agg["all_invoices"] or "").split(",") if x.strip() and x.strip() != "None"]
                    no_inv = ", ".join(inv_list) if inv_list else "-"
                    latest_inv_id = inv_agg["latest_id"]

            query = """
            SELECT 
                p.*, 
                m.kode AS mutu_kode, m.nama AS mutu_nama,
                pr.nama AS proyek_nama, pr.lokasi AS proyek_lokasi,
                k.nama_kendaraan, k.jenis_kendaraan,
                COALESCE(inv.no_invoice, '-') AS no_invoice
            FROM pengiriman p
            JOIN mutu_beton m ON p.mutu_beton_id = m.id
            JOIN proyek pr ON p.proyek_id = pr.id
            LEFT JOIN kendaraan k ON p.kendaraan_id = k.id
            LEFT JOIN invoice inv ON p.invoice_id = inv.id
            WHERE 1=1
            """
            params = []
            if invoice_id and proyek_id:
                query += " AND (p.invoice_id = ? OR (p.proyek_id = ? AND p.invoice_id IS NULL))"
                params.extend([invoice_id, proyek_id])
            elif invoice_id:
                query += " AND p.invoice_id = ?"
                params.append(invoice_id)
            elif proyek_id:
                query += " AND p.proyek_id = ?"
                params.append(proyek_id)

            query += " ORDER BY p.tanggal ASC, p.id ASC"
            cursor.execute(query, params)
            kiriman_list = [dict(row) for row in cursor.fetchall()]

            total_dikirim = sum(float(k.get("volume_m3") or 0) for k in kiriman_list)
            
            if vol_invoice <= 0:
                vol_invoice = total_dikirim

            sisa_volume = max(0.0, vol_invoice - total_dikirim)
            jumlah_kiriman = len(kiriman_list)
            status_str = "Selesai" if (sisa_volume <= 0.001 and (jumlah_kiriman > 0 or vol_invoice > 0)) else "Berjalan"

            return {
                "proyek_id": proyek_id,
                "proyek_nama": proyek_info.get("nama") or "Proyek",
                "proyek_lokasi": proyek_info.get("lokasi") or "-",
                "invoice_id": latest_inv_id,
                "no_invoice": no_inv,
                "total_volume_invoice": vol_invoice,
                "total_sudah_dikirim": total_dikirim,
                "sisa_pengiriman": sisa_volume,
                "jumlah_pengiriman": jumlah_kiriman,
                "status": status_str,
                "kiriman_list": kiriman_list
            }
