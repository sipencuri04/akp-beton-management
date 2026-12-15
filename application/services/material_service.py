"""
AKP-HEIMA-BETON - Material Service
Menangani aturan bisnis, validasi, dan koordinasi repository untuk Master Data Material.
"""

from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple
from infrastructure.database.repositories.material_repository import MaterialRepository


class MaterialService:
    def __init__(self, repository: Optional[MaterialRepository] = None):
        self.repository = repository or MaterialRepository()

    def get_all(self) -> List[Dict[str, Any]]:
        return self.repository.get_all()

    def get_by_id(self, mat_id: int) -> Optional[Dict[str, Any]]:
        return self.repository.get_by_id(mat_id)

    def get_solar_material(self) -> Optional[Dict[str, Any]]:
        return self.repository.get_solar_material()

    def save_material(self, kode: str, nama: str, satuan: str, stok_minimum: float = 0, 
                      harga_beli_terbaru: float = 0, keterangan: str = "", mat_id: Optional[int] = None,
                      stok_awal: float = 0.0) -> int:
        today = datetime.now().strftime("%Y-%m-%d")
        if mat_id:
            old_row = self.repository.get_by_id(mat_id)
            old_price = float(old_row["harga_beli_terbaru"] or 0) if old_row else 0.0

            self.repository.update(
                mat_id=mat_id,
                kode=kode,
                nama=nama,
                satuan=satuan,
                stok_awal=stok_awal,
                stok_minimum=stok_minimum,
                harga_beli_terbaru=harga_beli_terbaru,
                keterangan=keterangan
            )

            # Jika harga berubah, simpan ke histori
            if abs(old_price - harga_beli_terbaru) > 0.001 and harga_beli_terbaru > 0:
                self.repository.add_price_history(
                    material_id=mat_id,
                    tanggal=today,
                    harga_beli=harga_beli_terbaru,
                    keterangan="Penyesuaian di Master Data Material"
                )

            return mat_id
        else:
            new_id = self.repository.insert(
                kode=kode,
                nama=nama,
                satuan=satuan,
                stok_awal=stok_awal,
                stok_minimum=stok_minimum,
                harga_beli_terbaru=harga_beli_terbaru,
                keterangan=keterangan
            )

            if harga_beli_terbaru > 0:
                self.repository.add_price_history(
                    material_id=new_id,
                    tanggal=today,
                    harga_beli=harga_beli_terbaru,
                    keterangan="Harga Awal Material"
                )

            # Jika ada stok awal > 0, catat juga ke stok_masuk sebagai Saldo Awal
            if stok_awal > 0:
                self.repository.record_initial_stock_masuk(
                    material_id=new_id,
                    tanggal=today,
                    stok_awal=stok_awal,
                    harga_beli=harga_beli_terbaru
                )

            # Inisialisasi user_material_stok untuk semua user aktif
            self.repository.init_user_stocks_for_material(
                material_id=new_id,
                stok_awal=stok_awal
            )

            return new_id

    def delete_material(self, mat_id: int) -> Tuple[bool, str]:
        """Hapus material jika belum terpakai di resep, stok, atau pengiriman"""
        if self.repository.is_referenced_in_resep(mat_id):
            return False, "Material tidak dapat dihapus karena terdaftar dalam Resep Mutu Beton."
        if self.repository.is_referenced_in_stok_masuk(mat_id):
            return False, "Material tidak dapat dihapus karena memiliki riwayat stok masuk."
        if self.repository.is_referenced_in_pengiriman(mat_id):
            return False, "Material tidak dapat dihapus karena memiliki riwayat pengiriman cor."

        self.repository.delete(mat_id)
        return True, "Material berhasil dihapus."

    def update_material_price(self, material_id: int, harga_beli: float, 
                              tanggal: Optional[str] = None, keterangan: str = "") -> bool:
        """Mengupdate harga beli terbaru material dan mencatat ke histori tanpa menimpa data lama"""
        if harga_beli <= 0:
            return False
        tgl = tanggal or datetime.now().strftime("%Y-%m-%d")
        self.repository.update_price_only(material_id, harga_beli)
        self.repository.add_price_history(material_id, tgl, harga_beli, keterangan)
        return True

    def get_material_price_history(self, material_id: int) -> List[Dict[str, Any]]:
        return self.repository.get_price_history(material_id)
