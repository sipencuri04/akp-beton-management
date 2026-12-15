from typing import List, Dict, Any, Optional
from infrastructure.database.connection import get_connection

class ProduksiRepository:
    """Repository untuk transaksi pengiriman beton dan pengiriman_detail"""

    def get_by_id(self, pengiriman_id: int) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM pengiriman WHERE id = ?", (pengiriman_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_details_by_id(self, pengiriman_id: int) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT d.*, m.nama AS material_nama, m.satuan AS material_satuan, m.kode AS material_kode
            FROM pengiriman_detail d
            JOIN material m ON d.material_id = m.id
            WHERE d.pengiriman_id = ?
            ORDER BY m.nama ASC
            """, (pengiriman_id,))
            return [dict(row) for row in cursor.fetchall()]

    def get_riwayat_pengiriman(
        self,
        start_date: Optional[str] = None, 
        end_date: Optional[str] = None, 
        proyek_id: Optional[int] = None, 
        mutu_id: Optional[int] = None,
        search: Optional[str] = None,
        status_bbm: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT 
                p.*, 
                m.kode AS mutu_kode, m.nama AS mutu_nama,
                pr.nama AS proyek_nama, pr.lokasi AS proyek_lokasi,
                k.nama_kendaraan, k.jenis_kendaraan,
                COALESCE(inv.no_invoice, '-') AS no_invoice,
                inv.volume_total AS invoice_volume_total,
                inv.volume_terkirim AS invoice_volume_terkirim,
                inv.sisa_volume AS invoice_sisa_volume,
                inv.status AS invoice_status,
                (SELECT COALESCE(SUM(d.jumlah_terpakai), 0) 
                 FROM pengiriman_detail d 
                 JOIN material mat ON d.material_id = mat.id 
                 WHERE d.pengiriman_id = p.id AND (mat.kode = 'MAT-SMN' OR LOWER(mat.nama) LIKE '%semen%')) AS semen_terpakai
            FROM pengiriman p
            JOIN mutu_beton m ON p.mutu_beton_id = m.id
            JOIN proyek pr ON p.proyek_id = pr.id
            LEFT JOIN kendaraan k ON p.kendaraan_id = k.id
            LEFT JOIN invoice inv ON p.invoice_id = inv.id
            WHERE 1=1
            """
            params = []
            if start_date:
                query += " AND p.tanggal >= ?"
                params.append(start_date)
            if end_date:
                query += " AND p.tanggal <= ?"
                params.append(end_date)
            if proyek_id:
                query += " AND p.proyek_id = ?"
                params.append(proyek_id)
            if mutu_id:
                query += " AND p.mutu_beton_id = ?"
                params.append(mutu_id)
            if status_bbm and status_bbm != "all":
                if status_bbm == "Belum Diisi":
                    query += " AND (p.status_bbm IS NULL OR p.status_bbm = 'Belum Diisi')"
                else:
                    query += " AND p.status_bbm = ?"
                    params.append(status_bbm)
            if search:
                query += " AND (p.no_surat_jalan LIKE ? OR p.tujuan_pengiriman LIKE ? OR p.driver LIKE ? OR p.catatan LIKE ? OR p.no_plat_truk LIKE ? OR k.nama_kendaraan LIKE ?)"
                s = f"%{search.strip()}%"
                params.extend([s, s, s, s, s, s])
                
            query += " ORDER BY p.tanggal DESC, p.id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_riwayat_pengiriman_grouped(
        self,
        start_date: Optional[str] = None, 
        end_date: Optional[str] = None, 
        proyek_id: Optional[int] = None, 
        mutu_id: Optional[int] = None,
        search: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Mengambil data riwayat pengiriman yang digabungkan (grouped) STRICTLY per Proyek.
        """
        with get_connection() as conn:
            cursor = conn.cursor()
            
            # 1. Query pengiriman yang digroup strictly per proyek_id
            query = """
            SELECT 
                p.proyek_id,
                pr.nama AS proyek_nama,
                pr.lokasi AS proyek_lokasi,
                GROUP_CONCAT(DISTINCT m.kode) AS mutu_kode,
                MAX(p.mutu_beton_id) AS mutu_beton_id,
                MAX(m.nama) AS mutu_nama,
                GROUP_CONCAT(DISTINCT inv.no_invoice) AS all_invoices,
                MAX(p.invoice_id) AS latest_invoice_id,
                (
                    SELECT COALESCE(SUM(inv2.volume_total), 0) 
                    FROM invoice inv2 
                    WHERE inv2.proyek_id = p.proyek_id AND inv2.status != 'Batal'
                ) AS sum_invoice_vol,
                COUNT(p.id) AS jumlah_trip,
                SUM(p.volume_m3) AS total_vol_kirim,
                SUM(p.total_pendapatan) AS total_pendapatan_group,
                MIN(p.tanggal) AS min_tanggal,
                MAX(p.tanggal) AS max_tanggal,
                MAX(p.id) AS latest_pengiriman_id,
                GROUP_CONCAT(p.id) AS pengiriman_ids_str,
                GROUP_CONCAT(p.no_surat_jalan) AS all_surat_jalan,
                GROUP_CONCAT(p.driver) AS all_drivers
            FROM pengiriman p
            JOIN proyek pr ON p.proyek_id = pr.id
            LEFT JOIN mutu_beton m ON p.mutu_beton_id = m.id
            LEFT JOIN invoice inv ON p.invoice_id = inv.id
            WHERE 1=1
            """
            params = []
            if start_date:
                query += " AND SUBSTR(p.tanggal, 1, 10) >= ?"
                params.append(start_date[:10])
            if end_date:
                query += " AND SUBSTR(p.tanggal, 1, 10) <= ?"
                params.append(end_date[:10])
            if proyek_id:
                query += " AND p.proyek_id = ?"
                params.append(proyek_id)
            if mutu_id:
                query += " AND p.mutu_beton_id = ?"
                params.append(mutu_id)

            query += " GROUP BY p.proyek_id"

            if search:
                query += " HAVING (pr.nama LIKE ? OR all_invoices LIKE ? OR all_surat_jalan LIKE ? OR all_drivers LIKE ?)"
                s = f"%{search.strip()}%"
                params.extend([s, s, s, s])

            query += " ORDER BY MAX(p.tanggal) DESC, MAX(p.id) DESC"
            cursor.execute(query, params)
            rows = cursor.fetchall()
            
            seen_proyek_ids = set()
            results = []
            for r in rows:
                pr_id = r["proyek_id"]
                seen_proyek_ids.add(pr_id)

                tot_vol_inv = float(r["sum_invoice_vol"] or 0)
                tot_vol_kirim = float(r["total_vol_kirim"] or 0)
                
                total_vol_awal = tot_vol_inv if tot_vol_inv > 0 else tot_vol_kirim
                sisa_vol = max(0.0, total_vol_awal - tot_vol_kirim)
                
                if sisa_vol <= 0.001 and (tot_vol_kirim > 0 or tot_vol_inv > 0):
                    status_str = "Selesai"
                else:
                    status_str = "Dalam Pengiriman"
                    
                p_ids = [int(x) for x in str(r["pengiriman_ids_str"] or "").split(",") if x.strip()]
                
                invs_str = str(r["all_invoices"] or "").strip()
                invs_list = [x.strip() for x in invs_str.split(",") if x.strip() and x.strip() != "None"]
                no_inv_display = ", ".join(invs_list) if invs_list else "-"
                
                m_kode_str = str(r["mutu_kode"] or "").strip()
                m_kodes = [x.strip() for x in m_kode_str.split(",") if x.strip()]
                mutu_display = ", ".join(m_kodes) if m_kodes else (r["mutu_nama"] or "-")

                results.append({
                    "id": r["latest_pengiriman_id"],
                    "invoice_id": r["latest_invoice_id"],
                    "no_invoice": no_inv_display,
                    "proyek_id": pr_id,
                    "proyek_nama": r["proyek_nama"],
                    "proyek_lokasi": r["proyek_lokasi"],
                    "mutu_beton_id": r["mutu_beton_id"],
                    "mutu_kode": mutu_display,
                    "mutu_nama": r["mutu_nama"],
                    "total_volume_awal": total_vol_awal,
                    "total_volume_terkirim": tot_vol_kirim,
                    "sisa_volume": sisa_vol,
                    "status_proyek": status_str,
                    "jumlah_trip": int(r["jumlah_trip"] or 0),
                    "total_pendapatan": float(r["total_pendapatan_group"] or 0),
                    "pengiriman_ids": p_ids,
                    "tanggal_terakhir": r["max_tanggal"]
                })

            # 2. Sertakan proyek yang sudah ada Invoice tapi belum ada pengiriman trip (0 trip)
            inv_query = """
            SELECT 
                inv.proyek_id,
                pr.nama AS proyek_nama,
                pr.lokasi AS proyek_lokasi,
                GROUP_CONCAT(DISTINCT m.kode) AS mutu_kode,
                MAX(inv.mutu_beton_id) AS mutu_beton_id,
                MAX(m.nama) AS mutu_nama,
                GROUP_CONCAT(DISTINCT inv.no_invoice) AS all_invoices,
                MAX(inv.id) AS latest_invoice_id,
                SUM(inv.volume_total) AS invoice_vol_total,
                SUM(inv.volume_terkirim) AS invoice_vol_terkirim,
                SUM(inv.sisa_volume) AS invoice_sisa_volume,
                MAX(inv.tanggal) AS tanggal_invoice
            FROM invoice inv
            JOIN proyek pr ON inv.proyek_id = pr.id
            LEFT JOIN mutu_beton m ON inv.mutu_beton_id = m.id
            WHERE inv.status != 'Batal'
            """
            inv_params = []
            if proyek_id:
                inv_query += " AND inv.proyek_id = ?"
                inv_params.append(proyek_id)
            if mutu_id:
                inv_query += " AND inv.mutu_beton_id = ?"
                inv_params.append(mutu_id)
            if start_date:
                inv_query += " AND SUBSTR(inv.tanggal, 1, 10) >= ?"
                inv_params.append(start_date[:10])
            if end_date:
                inv_query += " AND SUBSTR(inv.tanggal, 1, 10) <= ?"
                inv_params.append(end_date[:10])

            inv_query += " GROUP BY inv.proyek_id"

            if search:
                inv_query += " HAVING (pr.nama LIKE ? OR all_invoices LIKE ?)"
                s = f"%{search.strip()}%"
                inv_params.extend([s, s])

            inv_query += " ORDER BY MAX(inv.tanggal) DESC, MAX(inv.id) DESC"
            cursor.execute(inv_query, inv_params)
            inv_rows = cursor.fetchall()

            for ir in inv_rows:
                p_id = ir["proyek_id"]
                if p_id not in seen_proyek_ids:
                    seen_proyek_ids.add(p_id)
                    tot_vol_inv = float(ir["invoice_vol_total"] or 0)
                    tot_vol_kirim = float(ir["invoice_vol_terkirim"] or 0)
                    sisa_vol = max(0.0, tot_vol_inv - tot_vol_kirim)
                    
                    if sisa_vol <= 0.001 and tot_vol_inv > 0:
                        status_str = "Selesai"
                    else:
                        status_str = "Dalam Pengiriman"

                    invs_str = str(ir["all_invoices"] or "").strip()
                    invs_list = [x.strip() for x in invs_str.split(",") if x.strip() and x.strip() != "None"]
                    no_inv_display = ", ".join(invs_list) if invs_list else "-"

                    m_kode_str = str(ir["mutu_kode"] or "").strip()
                    m_kodes = [x.strip() for x in m_kode_str.split(",") if x.strip()]
                    mutu_display = ", ".join(m_kodes) if m_kodes else (ir["mutu_nama"] or "-")

                    results.append({
                        "id": None,
                        "invoice_id": ir["latest_invoice_id"],
                        "no_invoice": no_inv_display,
                        "proyek_id": p_id,
                        "proyek_nama": ir["proyek_nama"],
                        "proyek_lokasi": ir["proyek_lokasi"],
                        "mutu_beton_id": ir["mutu_beton_id"],
                        "mutu_kode": mutu_display,
                        "mutu_nama": ir["mutu_nama"],
                        "total_volume_awal": tot_vol_inv,
                        "total_volume_terkirim": tot_vol_kirim,
                        "sisa_volume": sisa_vol,
                        "status_proyek": status_str,
                        "jumlah_trip": 0,
                        "total_pendapatan": 0.0,
                        "pengiriman_ids": [],
                        "tanggal_terakhir": ir["tanggal_invoice"]
                    })

            return results

    def get_pending_bbm(self, kendaraan_id: Optional[int] = None, no_plat: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT p.id, p.tanggal, p.no_surat_jalan, p.volume_m3, p.no_plat_truk, p.driver, p.tujuan_pengiriman,
                   p.proyek_id, pr.nama AS proyek_nama
            FROM pengiriman p
            LEFT JOIN proyek pr ON p.proyek_id = pr.id
            WHERE (p.status_bbm IS NULL OR p.status_bbm = 'Belum Diisi')
            """
            params = []
            if kendaraan_id:
                query += " AND (p.kendaraan_id = ? OR p.no_plat_truk IN (SELECT no_plat FROM kendaraan WHERE id = ?))"
                params.extend([kendaraan_id, kendaraan_id])
            elif no_plat:
                query += " AND p.no_plat_truk = ?"
                params.append(no_plat)
                
            query += " ORDER BY p.tanggal DESC, p.id DESC LIMIT 50"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_biaya_by_pengiriman_id(self, pengiriman_id: int) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM kas_kantor WHERE pengiriman_id = ? ORDER BY id DESC LIMIT 1", (pengiriman_id,))
            row = cursor.fetchone()
            return dict(row) if row else None
