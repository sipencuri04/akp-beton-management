"""
AKP-HEIMA-BETON - Material Repository
Operasi query database murni (CRUD) untuk tabel material dan material_harga_histori.
"""

from typing import List, Dict, Any, Optional
from ..connection import get_connection


class MaterialRepository:
    def get_all(self) -> List[Dict[str, Any]]:
        """Mengambil seluruh data material terurut berdasarkan nama"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM material ORDER BY nama ASC")
            return [dict(row) for row in cursor.fetchall()]

    def get_by_id(self, mat_id: int) -> Optional[Dict[str, Any]]:
        """Mengambil data material berdasarkan ID"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM material WHERE id = ?", (mat_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_solar_material(self) -> Optional[Dict[str, Any]]:
        """Mencari data master material Solar / BBM"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM material WHERE kode = 'MAT-SLR' OR LOWER(nama) LIKE '%solar%' OR LOWER(nama) LIKE '%bbm%' LIMIT 1")
            row = cursor.fetchone()
            if not row:
                cursor.execute("""
                INSERT INTO material (kode, nama, satuan, stok_saat_ini, stok_minimum, harga_beli_terbaru, keterangan)
                VALUES ('MAT-SLR', 'Solar', 'liter', 0, 500, 14500.0, 'Bahan bakar operasional genset/loader/mixer')
                """)
                cursor.execute("SELECT * FROM material WHERE id = ?", (cursor.lastrowid,))
                row = cursor.fetchone()
                conn.commit()
            return dict(row) if row else None

    def insert(self, kode: str, nama: str, satuan: str, stok_awal: float, 
               stok_minimum: float, harga_beli_terbaru: float, keterangan: str) -> int:
        """Menyimpan record baru material"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO material (kode, nama, satuan, stok_saat_ini, stok_minimum, harga_beli_terbaru, keterangan)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (kode.strip(), nama.strip(), satuan.strip(), stok_awal, stok_minimum, harga_beli_terbaru, keterangan.strip()))
            new_id = cursor.lastrowid
            conn.commit()
            return new_id

    def update(self, mat_id: int, kode: str, nama: str, satuan: str, stok_awal: float,
               stok_minimum: float, harga_beli_terbaru: float, keterangan: str):
        """Memperbarui record material yang sudah ada"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            UPDATE material 
            SET kode = ?, nama = ?, satuan = ?, stok_saat_ini = ?, stok_minimum = ?, harga_beli_terbaru = ?, keterangan = ?
            WHERE id = ?
            """, (kode.strip(), nama.strip(), satuan.strip(), stok_awal, stok_minimum, harga_beli_terbaru, keterangan.strip(), mat_id))
            conn.commit()

    def delete(self, mat_id: int):
        """Menghapus material dari tabel material"""
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM material WHERE id = ?", (mat_id,))
            conn.commit()

    def is_referenced_in_resep(self, mat_id: int) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM mutu_beton_resep WHERE material_id = ?", (mat_id,))
            return cursor.fetchone()[0] > 0

    def is_referenced_in_stok_masuk(self, mat_id: int) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM stok_masuk WHERE material_id = ?", (mat_id,))
            return cursor.fetchone()[0] > 0

    def is_referenced_in_pengiriman(self, mat_id: int) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM pengiriman_detail WHERE material_id = ?", (mat_id,))
            return cursor.fetchone()[0] > 0

    def update_price_only(self, material_id: int, harga_beli: float):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE material SET harga_beli_terbaru = ? WHERE id = ?", (harga_beli, material_id))
            conn.commit()

    def add_price_history(self, material_id: int, tanggal: str, harga_beli: float, keterangan: str):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO material_harga_histori (material_id, tanggal, harga_beli, keterangan)
            VALUES (?, ?, ?, ?)
            """, (material_id, tanggal, harga_beli, keterangan.strip()))
            conn.commit()

    def get_price_history(self, material_id: int) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT h.*, m.nama AS material_nama, m.satuan AS material_satuan, m.kode AS material_kode
            FROM material_harga_histori h
            JOIN material m ON h.material_id = m.id
            WHERE h.material_id = ?
            ORDER BY h.tanggal DESC, h.id DESC
            """, (material_id,))
            return [dict(row) for row in cursor.fetchall()]

    def record_initial_stock_masuk(self, material_id: int, tanggal: str, stok_awal: float, harga_beli: float):
        tot_biaya = stok_awal * harga_beli
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO stok_masuk (material_id, tanggal, jumlah, supplier, harga_satuan, total_biaya, keterangan)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (material_id, tanggal, stok_awal, "Saldo Awal", harga_beli, tot_biaya, "Stok Awal Master Material"))
            conn.commit()

    def init_user_stocks_for_material(self, material_id: int, stok_awal: float):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE is_active = 1")
            all_users = cursor.fetchall()
            for u in all_users:
                cursor.execute("""
                INSERT OR IGNORE INTO user_material_stok (user_id, material_id, stok_saat_ini)
                VALUES (?, ?, ?)
                """, (u["id"], material_id, stok_awal))
            conn.commit()
