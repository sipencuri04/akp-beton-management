"""
AKP-HEIMA-BETON - Mutu Beton Repository
Operasi query database murni untuk tabel mutu_beton dan mutu_beton_resep.
"""

from typing import List, Dict, Any, Optional
from ..connection import get_connection


class MutuBetonRepository:
    def get_all(self) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM mutu_beton")
            return [dict(row) for row in cursor.fetchall()]

    def get_by_id(self, mutu_id: int) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM mutu_beton WHERE id = ?", (mutu_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_by_kode(self, kode: str) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM mutu_beton WHERE kode = ?", (kode,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_resep_by_mutu_id(self, mutu_id: int) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT r.id, r.mutu_beton_id, r.material_id, r.jumlah_per_m3,
                   m.kode AS material_kode, m.nama AS material_nama, m.satuan AS material_satuan,
                   m.harga_beli_terbaru
            FROM mutu_beton_resep r
            JOIN material m ON r.material_id = m.id
            WHERE r.mutu_beton_id = ?
            ORDER BY m.nama ASC
            """, (mutu_id,))
            rows = [dict(row) for row in cursor.fetchall()]
            for r in rows:
                r["subtotal_biaya"] = (float(r["jumlah_per_m3"] or 0) * float(r["harga_beli_terbaru"] or 0))
            return rows

    def insert(self, kode: str, nama: str, keterangan: str, harga_jual_per_m3: float, biaya_operasional_per_m3: float) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO mutu_beton (kode, nama, keterangan, harga_jual_per_m3, biaya_operasional_per_m3) 
            VALUES (?, ?, ?, ?, ?)
            """, (kode.strip(), nama.strip(), keterangan.strip(), harga_jual_per_m3, biaya_operasional_per_m3))
            new_id = cursor.lastrowid
            conn.commit()
            return new_id

    def update(self, mutu_id: int, kode: str, nama: str, keterangan: str, harga_jual_per_m3: float, biaya_operasional_per_m3: float):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            UPDATE mutu_beton 
            SET kode = ?, nama = ?, keterangan = ?, harga_jual_per_m3 = ?, biaya_operasional_per_m3 = ?
            WHERE id = ?
            """, (kode.strip(), nama.strip(), keterangan.strip(), harga_jual_per_m3, biaya_operasional_per_m3, mutu_id))
            conn.commit()

    def replace_resep_items(self, mutu_id: int, resep_items: List[Dict[str, Any]]):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM mutu_beton_resep WHERE mutu_beton_id = ?", (mutu_id,))
            for item in resep_items:
                mat_id = item['material_id']
                qty = float(item['jumlah_per_m3'])
                if qty > 0:
                    cursor.execute("""
                    INSERT INTO mutu_beton_resep (mutu_beton_id, material_id, jumlah_per_m3)
                    VALUES (?, ?, ?)
                    """, (mutu_id, mat_id, qty))
            conn.commit()

    def delete(self, mutu_id: int):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM mutu_beton WHERE id = ?", (mutu_id,))
            conn.commit()

    def is_referenced_in_pengiriman(self, mutu_id: int) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM pengiriman WHERE mutu_beton_id = ?", (mutu_id,))
            return cursor.fetchone()[0] > 0
