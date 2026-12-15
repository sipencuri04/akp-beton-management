"""
AKP-HEIMA-BETON - Stok Repository
Operasi query database murni untuk stok masuk, pembuangan material, kartu stok, dan stok individual user.
"""

from typing import List, Dict, Any, Optional, Tuple
from ..connection import get_connection


class StokRepository:
    # --------------------------------------------------------------------------
    # STOK MASUK
    # --------------------------------------------------------------------------
    def insert_stok_masuk(self, material_id: int, tanggal: str, jumlah: float,
                          no_plat: str, supplier: str, harga_satuan: float,
                          total_biaya: float, pembayaran_semen_id: Optional[int],
                          keterangan: str, kategori_piutang: str, jatuh_tempo: str,
                          tanggal_datang: Optional[str]) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO stok_masuk (material_id, tanggal, jumlah, no_plat, supplier, harga_satuan, total_biaya, pembayaran_semen_id, keterangan, kategori_piutang, jatuh_tempo, tanggal_datang)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (material_id, tanggal, jumlah, no_plat.strip(), supplier.strip(), harga_satuan, total_biaya, pembayaran_semen_id, keterangan.strip(), kategori_piutang, jatuh_tempo, tanggal_datang))
            stok_id = cursor.lastrowid
            if pembayaran_semen_id:
                cursor.execute("UPDATE pembayaran_semen SET stok_masuk_id = ? WHERE id = ?", (stok_id, pembayaran_semen_id))
            conn.commit()
            return stok_id

    def get_stok_masuk_by_id(self, stok_id: int) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM stok_masuk WHERE id = ?", (stok_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_riwayat_stok_masuk(self, material_id: Optional[int] = None,
                               start_date: Optional[str] = None,
                               end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT s.*, m.nama AS material_nama, m.satuan AS material_satuan, m.kode AS material_kode
            FROM stok_masuk s
            JOIN material m ON s.material_id = m.id
            WHERE 1=1
            """
            params = []
            if material_id:
                query += " AND s.material_id = ?"
                params.append(material_id)
            if start_date:
                query += " AND s.tanggal >= ?"
                params.append(start_date)
            if end_date:
                query += " AND s.tanggal <= ?"
                params.append(end_date)
                
            query += " ORDER BY s.tanggal DESC, s.id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def update_stok_masuk_tanggal_datang(self, stok_masuk_id: int, clean_dtg: str):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE stok_masuk SET tanggal_datang = ? WHERE id = ?", (clean_dtg, stok_masuk_id))
            cursor.execute("""
            UPDATE pembayaran_semen 
            SET tanggal_datang = ? 
            WHERE stok_masuk_id = ? OR id = (SELECT pembayaran_semen_id FROM stok_masuk WHERE id = ?)
            """, (clean_dtg, stok_masuk_id, stok_masuk_id))
            conn.commit()

    def delete_stok_masuk(self, stok_id: int, semen_id: Optional[int]):
        with get_connection() as conn:
            cursor = conn.cursor()
            if semen_id:
                cursor.execute("UPDATE pembayaran_semen_cicilan SET pembayaran_semen_id = NULL WHERE pembayaran_semen_id = ?", (semen_id,))
                cursor.execute("DELETE FROM pembayaran_semen WHERE id = ?", (semen_id,))
            cursor.execute("DELETE FROM stok_masuk WHERE id = ?", (stok_id,))
            conn.commit()

    # --------------------------------------------------------------------------
    # KARTU STOK REKAPITULASI
    # --------------------------------------------------------------------------
    def get_rekap_kartu_stok(self) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT 
                m.id, m.kode, m.nama, m.satuan, m.stok_saat_ini, m.stok_minimum, m.harga_beli_terbaru,
                COALESCE((SELECT SUM(s.jumlah) FROM stok_masuk s WHERE s.material_id = m.id AND s.tanggal_datang IS NOT NULL AND s.tanggal_datang != '' AND s.tanggal_datang != '-'), 0) AS total_masuk,
                COALESCE((SELECT SUM(d.jumlah_terpakai) FROM pengiriman_detail d WHERE d.material_id = m.id), 0) AS total_terpakai,
                COALESCE((SELECT SUM(p.jumlah) FROM material_pembuangan p WHERE p.material_id = m.id), 0) AS total_dibuang,
                (m.stok_saat_ini * m.harga_beli_terbaru) AS nilai_aset_stok
            FROM material m
            ORDER BY m.nama ASC
            """)
            return [dict(row) for row in cursor.fetchall()]

    # --------------------------------------------------------------------------
    # MATERIAL FISIK UPDATE HELPER
    # --------------------------------------------------------------------------
    def add_physical_stock(self, material_id: int, jumlah: float, harga_beli: float = 0.0,
                           tanggal: Optional[str] = None, supplier: str = "Supplier"):
        with get_connection() as conn:
            cursor = conn.cursor()
            if harga_beli > 0:
                cursor.execute("""
                UPDATE material 
                SET stok_saat_ini = stok_saat_ini + ?, harga_beli_terbaru = ? 
                WHERE id = ?
                """, (jumlah, harga_beli, material_id))
                
                tgl = tanggal or ""
                cursor.execute("""
                INSERT INTO material_harga_histori (material_id, tanggal, harga_beli, keterangan)
                VALUES (?, ?, ?, ?)
                """, (material_id, tgl, harga_beli, f"Penerimaan Stok ({supplier})"))
            else:
                cursor.execute("UPDATE material SET stok_saat_ini = stok_saat_ini + ? WHERE id = ?", (jumlah, material_id))
            conn.commit()

    def reduce_physical_stock(self, material_id: int, jumlah: float):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE material SET stok_saat_ini = stok_saat_ini - ? WHERE id = ?", (jumlah, material_id))
            conn.commit()

    def update_harga_terbaru_only(self, material_id: int, harga_beli: float):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE material SET harga_beli_terbaru = ? WHERE id = ?", (harga_beli, material_id))
            conn.commit()

    def insert_hutang_semen(self, no_do: str, supp_str: str, tanggal: str, clean_tgl_dtg: Optional[str],
                            jumlah_ton: float, harga_per_ton: float, total_biaya: float, ket_str: str,
                            clean_kat: str, material_id: int, actual_jt: str) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO pembayaran_semen (no_order, supplier, tanggal_order, tanggal_datang, jumlah_ton, harga_per_ton, total_harga, keterangan, kategori_piutang, material_id, jatuh_tempo)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (no_do, supp_str, tanggal, clean_tgl_dtg, jumlah_ton, harga_per_ton, total_biaya, ket_str, clean_kat, material_id, actual_jt))
            pembayaran_semen_id = cursor.lastrowid
            conn.commit()
            return pembayaran_semen_id

    # --------------------------------------------------------------------------
    # PEMBUANGAN MATERIAL (WASTE)
    # --------------------------------------------------------------------------
    def insert_pembuangan(self, material_id: int, tanggal: str, jumlah: float,
                          satuan: str, alasan: str, petugas: str, user_id: Optional[int]) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT INTO material_pembuangan (material_id, tanggal, jumlah, satuan, alasan, petugas, user_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (material_id, tanggal, jumlah, satuan, alasan, petugas, user_id))
            buang_id = cursor.lastrowid
            cursor.execute("UPDATE material SET stok_saat_ini = stok_saat_ini - ? WHERE id = ?", (jumlah, material_id))
            conn.commit()
            return buang_id

    def get_riwayat_pembuangan(self, material_id: Optional[int] = None,
                               start_date: Optional[str] = None,
                               end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT 
                p.id, p.material_id, p.tanggal, p.jumlah, p.satuan, p.alasan, p.petugas, p.user_id, p.created_at,
                m.kode AS material_kode, m.nama AS material_nama, m.harga_beli_terbaru
            FROM material_pembuangan p
            JOIN material m ON p.material_id = m.id
            WHERE 1=1
            """
            params = []
            if material_id:
                query += " AND p.material_id = ?"
                params.append(material_id)
            if start_date:
                query += " AND p.tanggal >= ?"
                params.append(start_date)
            if end_date:
                query += " AND p.tanggal <= ?"
                params.append(end_date)
            query += " ORDER BY p.tanggal DESC, p.id DESC"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]

    def delete_pembuangan(self, pembuangan_id: int) -> Optional[Tuple[int, float]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT material_id, jumlah FROM material_pembuangan WHERE id = ?", (pembuangan_id,))
            row = cursor.fetchone()
            if not row:
                return None
            mat_id = row["material_id"]
            qty = float(row["jumlah"] or 0)
            cursor.execute("UPDATE material SET stok_saat_ini = stok_saat_ini + ? WHERE id = ?", (qty, mat_id))
            cursor.execute("DELETE FROM material_pembuangan WHERE id = ?", (pembuangan_id,))
            conn.commit()
            return (mat_id, qty)

    # --------------------------------------------------------------------------
    # INDIVIDUAL USER STOCK & LOG
    # --------------------------------------------------------------------------
    def init_user_stok_for_material(self, user_id: int, material_id: int, stok_awal: float = 0.0):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            INSERT OR IGNORE INTO user_material_stok (user_id, material_id, stok_saat_ini)
            VALUES (?, ?, ?)
            """, (user_id, material_id, stok_awal))
            conn.commit()

    def init_user_stok_for_all_materials(self, user_id: int):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, stok_saat_ini FROM material")
            materials = cursor.fetchall()
            for mat in materials:
                cursor.execute("""
                INSERT OR IGNORE INTO user_material_stok (user_id, material_id, stok_saat_ini)
                VALUES (?, ?, ?)
                """, (user_id, mat["id"], float(mat["stok_saat_ini"] or 0)))
            conn.commit()

    def get_user_stok(self, user_id: int, material_id: int) -> float:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT stok_saat_ini FROM user_material_stok WHERE user_id = ? AND material_id = ?", (user_id, material_id))
            row = cursor.fetchone()
            return float(row["stok_saat_ini"]) if row else 0.0

    def get_all_user_stok(self, user_id: int) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT 
                ums.material_id,
                ums.stok_saat_ini AS stok_user,
                ums.updated_at,
                m.kode, m.nama, m.satuan, m.stok_minimum, m.harga_beli_terbaru,
                m.stok_saat_ini AS stok_global
            FROM user_material_stok ums
            JOIN material m ON ums.material_id = m.id
            WHERE ums.user_id = ?
            ORDER BY m.nama ASC
            """, (user_id,))
            return [dict(row) for row in cursor.fetchall()]

    def sync_shared_stok_masuk_to_all_users(self, material_id: int, jumlah: float, stok_masuk_id: int, tanggal: str):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE is_active = 1")
            all_users = cursor.fetchall()
            for u in all_users:
                uid = u["id"]
                cursor.execute("""
                INSERT INTO user_material_stok (user_id, material_id, stok_saat_ini, updated_at)
                VALUES (?, ?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(user_id, material_id) DO UPDATE SET
                    stok_saat_ini = stok_saat_ini + ?,
                    updated_at = CURRENT_TIMESTAMP
                """, (uid, material_id, jumlah, jumlah))
                cursor.execute("""
                INSERT INTO user_stok_log (user_id, material_id, tipe, jumlah, referensi_id, keterangan)
                VALUES (?, ?, 'masuk_shared', ?, ?, ?)
                """, (uid, material_id, jumlah, stok_masuk_id, f"Stok masuk bersama tgl {tanggal}"))
            conn.commit()

    def rollback_shared_stok_masuk_from_all_users(self, material_id: int, jumlah: float, stok_masuk_id: int):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM users WHERE is_active = 1")
            all_users = cursor.fetchall()
            for u in all_users:
                uid = u["id"]
                cursor.execute("""
                UPDATE user_material_stok 
                SET stok_saat_ini = MAX(0, stok_saat_ini - ?), updated_at = CURRENT_TIMESTAMP
                WHERE user_id = ? AND material_id = ?
                """, (jumlah, uid, material_id))
                cursor.execute("""
                INSERT INTO user_stok_log (user_id, material_id, tipe, jumlah, referensi_id, keterangan)
                VALUES (?, ?, 'masuk_shared_rollback', ?, ?, 'Rollback: hapus stok masuk')
                """, (uid, material_id, jumlah, stok_masuk_id))
            conn.commit()

    def reduce_user_stok(self, user_id: int, material_id: int, jumlah: float,
                         referensi_id: Optional[int] = None, keterangan: str = ""):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            UPDATE user_material_stok 
            SET stok_saat_ini = MAX(0, stok_saat_ini - ?), updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND material_id = ?
            """, (jumlah, user_id, material_id))
            cursor.execute("""
            INSERT INTO user_stok_log (user_id, material_id, tipe, jumlah, referensi_id, keterangan)
            VALUES (?, ?, 'keluar_individual', ?, ?, ?)
            """, (user_id, material_id, jumlah, referensi_id, keterangan or "Pemakaian pengiriman"))
            conn.commit()

    def restore_user_stok(self, user_id: int, material_id: int, jumlah: float,
                          referensi_id: Optional[int] = None, keterangan: str = ""):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            UPDATE user_material_stok 
            SET stok_saat_ini = stok_saat_ini + ?, updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND material_id = ?
            """, (jumlah, user_id, material_id))
            cursor.execute("""
            INSERT INTO user_stok_log (user_id, material_id, tipe, jumlah, referensi_id, keterangan)
            VALUES (?, ?, 'keluar_individual_rollback', ?, ?, ?)
            """, (user_id, material_id, jumlah, referensi_id, keterangan or "Rollback pembatalan pengiriman"))
            conn.commit()

    def get_user_stok_log(self, user_id: int, material_id: Optional[int] = None) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            query = """
            SELECT usl.*, m.nama AS material_nama, m.satuan
            FROM user_stok_log usl
            JOIN material m ON usl.material_id = m.id
            WHERE usl.user_id = ?
            """
            params = [user_id]
            if material_id:
                query += " AND usl.material_id = ?"
                params.append(material_id)
            query += " ORDER BY usl.created_at DESC LIMIT 500"
            cursor.execute(query, params)
            return [dict(row) for row in cursor.fetchall()]
