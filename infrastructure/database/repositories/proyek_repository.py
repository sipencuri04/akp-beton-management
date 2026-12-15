"""
AKP-HEIMA-BETON - Proyek Repository
Operasi query database murni untuk tabel proyek.
"""

from typing import List, Dict, Any, Optional
from ..connection import get_connection


class ProyekRepository:
    def sync_all_proyek_status_from_cursor(self, cursor):
        """Helper internal untuk sinkronisasi status proyek berdasarkan invoice berjalan"""
        try:
            # 1. Update proyek yang SEMUA invoicenya selesai -> status 'selesai'
            cursor.execute("""
            UPDATE proyek 
            SET status = 'selesai'
            WHERE id IN (
                SELECT p.id 
                FROM proyek p
                JOIN invoice inv ON inv.proyek_id = p.id
                WHERE inv.status != 'Batal'
                GROUP BY p.id
                HAVING COUNT(inv.id) > 0 
                   AND SUM(CASE WHEN inv.status = 'Berjalan' THEN 1 ELSE 0 END) = 0
                   AND SUM(inv.sisa_volume) <= 0.001
            ) AND status = 'aktif'
            """)

            # 2. Re-aktifkan jika ada invoice berjalan
            cursor.execute("""
            UPDATE proyek 
            SET status = 'aktif'
            WHERE id IN (
                SELECT p.id 
                FROM proyek p
                JOIN invoice inv ON inv.proyek_id = p.id
                WHERE inv.status != 'Batal'
                GROUP BY p.id
                HAVING SUM(inv.sisa_volume) > 0.001
            ) AND status = 'selesai'
            """)
        except Exception:
            pass

    def sync_all_status(self):
        with get_connection() as conn:
            cursor = conn.cursor()
            self.sync_all_proyek_status_from_cursor(cursor)
            conn.commit()

    def get_all(self, only_active: bool = False, tipe_proyek: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            self.sync_all_proyek_status_from_cursor(cursor)
            conn.commit()
            params = []
            conds = []
            if only_active:
                conds.append("status = 'aktif'")
            if tipe_proyek and tipe_proyek in ("dalam", "luar"):
                conds.append("tipe_proyek = ?")
                params.append(tipe_proyek)
            where = ("WHERE " + " AND ".join(conds)) if conds else ""
            cursor.execute(f"SELECT * FROM proyek {where} ORDER BY status ASC, nama ASC", params)
            return [dict(row) for row in cursor.fetchall()]

    def get_by_id(self, proyek_id: int) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM proyek WHERE id = ?", (proyek_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def insert(self, nama: str, lokasi: str, status: str, keterangan: str, tipe_proyek: str) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO proyek (nama, lokasi, status, keterangan, tipe_proyek) VALUES (?, ?, ?, ?, ?)
            """, (nama.strip(), lokasi.strip(), status, keterangan.strip(), tipe_proyek))
            new_id = cursor.lastrowid
            conn.commit()
            return new_id

    def update(self, proyek_id: int, nama: str, lokasi: str, status: str, keterangan: str, tipe_proyek: str):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            UPDATE proyek SET nama = ?, lokasi = ?, status = ?, keterangan = ?, tipe_proyek = ? WHERE id = ?
            """, (nama.strip(), lokasi.strip(), status, keterangan.strip(), tipe_proyek, proyek_id))
            conn.commit()

    def delete(self, proyek_id: int):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM proyek WHERE id = ?", (proyek_id,))
            conn.commit()

    def is_referenced_in_pengiriman(self, proyek_id: int) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM pengiriman WHERE proyek_id = ?", (proyek_id,))
            return cursor.fetchone()[0] > 0

    def is_referenced_in_piutang(self, proyek_id: int) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM proyek_piutang WHERE proyek_id = ?", (proyek_id,))
            return cursor.fetchone()[0] > 0
