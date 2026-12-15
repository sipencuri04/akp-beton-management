from typing import List, Dict, Any, Optional
from infrastructure.database.connection import get_connection

class InvoiceRepository:
    """Repository untuk operasi data tabel invoice"""

    def get_count_by_prefix(self, prefix: str) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM invoice WHERE no_invoice LIKE ?", (prefix,))
            return cursor.fetchone()[0]

    def get_by_no(self, no_invoice: str) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM invoice WHERE UPPER(no_invoice) = ?", (no_invoice.upper(),))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_by_id(self, invoice_id: int) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT 
                inv.*,
                p.nama AS proyek_nama, p.lokasi AS proyek_lokasi, COALESCE(p.tipe_proyek, 'luar') AS tipe_proyek,
                m.kode AS mutu_kode, m.nama AS mutu_nama,
                (SELECT COUNT(*) FROM pengiriman pg WHERE pg.invoice_id = inv.id) AS jumlah_kiriman
            FROM invoice inv
            JOIN proyek p ON inv.proyek_id = p.id
            JOIN mutu_beton m ON inv.mutu_beton_id = m.id
            WHERE inv.id = ?
            """, (invoice_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_active_invoices(self, proyek_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT 
                inv.*,
                p.nama AS proyek_nama, p.lokasi AS proyek_lokasi, COALESCE(p.tipe_proyek, 'luar') AS tipe_proyek,
                m.kode AS mutu_kode, m.nama AS mutu_nama,
                (SELECT COUNT(*) FROM pengiriman pg WHERE pg.invoice_id = inv.id) AS jumlah_kiriman
            FROM invoice inv
            JOIN proyek p ON inv.proyek_id = p.id
            JOIN mutu_beton m ON inv.mutu_beton_id = m.id
            WHERE inv.sisa_volume > 0 AND inv.status != 'Batal'
            """
            params = []
            if proyek_id:
                query += " AND inv.proyek_id = ?"
                params.append(proyek_id)
            query += " ORDER BY inv.tanggal DESC, inv.id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def get_all(self, proyek_id: Optional[int] = None, status: Optional[str] = None, search: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT 
                inv.*,
                p.nama AS proyek_nama, p.lokasi AS proyek_lokasi, COALESCE(p.tipe_proyek, 'luar') AS tipe_proyek,
                m.kode AS mutu_kode, m.nama AS mutu_nama,
                (SELECT COUNT(*) FROM pengiriman pg WHERE pg.invoice_id = inv.id) AS jumlah_kiriman
            FROM invoice inv
            JOIN proyek p ON inv.proyek_id = p.id
            JOIN mutu_beton m ON inv.mutu_beton_id = m.id
            WHERE 1=1
            """
            params = []
            if proyek_id:
                query += " AND inv.proyek_id = ?"
                params.append(proyek_id)
            if status and status != "all":
                query += " AND inv.status = ?"
                params.append(status)
            if search:
                query += " AND (inv.no_invoice LIKE ? OR p.nama LIKE ? OR inv.keterangan LIKE ? OR m.kode LIKE ?)"
                s = f"%{search.strip()}%"
                params.extend([s, s, s, s])
            query += " ORDER BY inv.tanggal DESC, inv.id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]
