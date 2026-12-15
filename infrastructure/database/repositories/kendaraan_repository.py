from typing import List, Dict, Any, Optional, Tuple
from infrastructure.database.connection import get_connection


class KendaraanRepository:
    """Repository untuk armada kendaraan dan status operasional"""

    def get_all(
        self,
        status: Optional[str] = None, 
        search: Optional[str] = None, 
        jenis: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            conds = []
            params = []
            if status and status.lower() != "semua":
                conds.append("status = ?")
                params.append(status.lower())
            if jenis and jenis.lower() != "semua":
                conds.append("jenis_kendaraan = ?")
                params.append(jenis)
            if search:
                conds.append("(no_plat LIKE ? OR nama_kendaraan LIKE ? OR driver_default LIKE ? OR keterangan_operasional LIKE ?)")
                s = f"%{search.strip()}%"
                params.extend([s, s, s, s])
            
            where = ("WHERE " + " AND ".join(conds)) if conds else ""
            cursor.execute(f"SELECT * FROM kendaraan {where} ORDER BY CASE status WHEN 'operasional' THEN 1 WHEN 'tersedia' THEN 2 WHEN 'maintenance' THEN 3 ELSE 4 END, no_plat ASC", params)
            return [dict(row) for row in cursor.fetchall()]

    def get_by_id(self, kendaraan_id: int) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM kendaraan WHERE id = ?", (kendaraan_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_by_plat(self, no_plat: str) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM kendaraan WHERE UPPER(no_plat) = ?", (no_plat.strip().upper(),))
            row = cursor.fetchone()
            return dict(row) if row else None

    def save(
        self,
        no_plat: str, 
        nama_kendaraan: str = "", 
        jenis_kendaraan: str = "Truk Mixer",
        kapasitas_m3: float = 0.0, 
        driver_default: str = "", 
        status: str = "tersedia",
        keterangan_operasional: str = "", 
        catatan: str = "", 
        kendaraan_id: Optional[int] = None
    ) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            no_plat_clean = no_plat.strip().upper()
            if kendaraan_id:
                cursor.execute("""
                UPDATE kendaraan 
                SET no_plat = ?, nama_kendaraan = ?, jenis_kendaraan = ?, kapasitas_m3 = ?,
                    driver_default = ?, status = ?, keterangan_operasional = ?, catatan = ?,
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """, (no_plat_clean, nama_kendaraan.strip(), jenis_kendaraan.strip(),
                      float(kapasitas_m3 or 0), driver_default.strip(), status,
                      keterangan_operasional.strip(), catatan.strip(), kendaraan_id))
                conn.commit()
                return kendaraan_id
            else:
                cursor.execute("""
                INSERT INTO kendaraan (no_plat, nama_kendaraan, jenis_kendaraan, kapasitas_m3,
                                       driver_default, status, keterangan_operasional, catatan)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (no_plat_clean, nama_kendaraan.strip(), jenis_kendaraan.strip(),
                      float(kapasitas_m3 or 0), driver_default.strip(), status,
                      keterangan_operasional.strip(), catatan.strip()))
                conn.commit()
                return cursor.lastrowid

    def delete(self, kendaraan_id: int) -> Tuple[bool, str]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT no_plat, nama_kendaraan FROM kendaraan WHERE id = ?", (kendaraan_id,))
            row = cursor.fetchone()
            if not row:
                return False, "Data armada tidak ditemukan."
                
            plat = row["no_plat"]
            
            # Cek apakah ada riwayat pengeluaran kas kantor
            cursor.execute("SELECT COUNT(*) FROM kas_kantor WHERE kendaraan_id = ?", (kendaraan_id,))
            cnt_kas = cursor.fetchone()[0]
            
            # Cek apakah ada riwayat pengiriman cor
            cursor.execute("SELECT COUNT(*) FROM pengiriman WHERE kendaraan_id = ? OR UPPER(no_plat_truk) = ?", (kendaraan_id, plat.upper()))
            cnt_kirim = cursor.fetchone()[0]
            
            if cnt_kas > 0 or cnt_kirim > 0:
                return False, (
                    f"Armada '{plat}' tidak dapat dihapus permanen karena memiliki data historis transaksi "
                    f"({cnt_kas} nota biaya kas, {cnt_kirim} pengiriman cor).\n\n"
                    f"Silakan ubah status armada menjadi 'Nonaktif' untuk mengarsipkannya agar pembukuan tetap konsisten."
                )
                
            cursor.execute("DELETE FROM kendaraan WHERE id = ?", (kendaraan_id,))
            conn.commit()
            return True, f"Armada {plat} berhasil dihapus."

    def update_status_operasional(
        self,
        kendaraan_id_or_plat, 
        status: str, 
        keterangan_operasional: str = ""
    ) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            if isinstance(kendaraan_id_or_plat, int) or (isinstance(kendaraan_id_or_plat, str) and kendaraan_id_or_plat.isdigit()):
                cursor.execute("""
                UPDATE kendaraan 
                SET status = ?, keterangan_operasional = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
                """, (status, keterangan_operasional.strip(), int(kendaraan_id_or_plat)))
            else:
                plat_clean = str(kendaraan_id_or_plat).strip().upper()
                cursor.execute("""
                UPDATE kendaraan 
                SET status = ?, keterangan_operasional = ?, updated_at = CURRENT_TIMESTAMP
                WHERE UPPER(no_plat) = ?
                """, (status, keterangan_operasional.strip(), plat_clean))
            conn.commit()
            return cursor.rowcount > 0

    def get_rekap_status(self) -> Dict[str, int]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM kendaraan")
            total = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM kendaraan WHERE status = 'operasional'")
            operasional = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM kendaraan WHERE status = 'tersedia'")
            tersedia = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM kendaraan WHERE status = 'maintenance'")
            maintenance = cursor.fetchone()[0]
            return {
                "total": total,
                "operasional": operasional,
                "tersedia": tersedia,
                "maintenance": maintenance
            }
