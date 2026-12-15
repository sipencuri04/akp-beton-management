"""
AKP-HEIMA-BETON - Proyek Service
Menangani aturan bisnis, validasi integritas relasi, dan sinkronisasi status proyek.
"""

from typing import List, Dict, Any, Optional, Tuple
from infrastructure.database.repositories.proyek_repository import ProyekRepository


class ProyekService:
    def __init__(self, repository: Optional[ProyekRepository] = None):
        self.repository = repository or ProyekRepository()

    def get_all(self, only_active: bool = False, tipe_proyek: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.get_all(only_active=only_active, tipe_proyek=tipe_proyek)

    def get_by_id(self, proyek_id: int) -> Optional[Dict[str, Any]]:
        return self.repository.get_by_id(proyek_id)

    def save_proyek(self, nama: str, lokasi: str, status: str = "aktif", keterangan: str = "",
                    proyek_id: Optional[int] = None, tipe_proyek: str = "luar") -> int:
        tipe = tipe_proyek if tipe_proyek in ("dalam", "luar") else "luar"
        if proyek_id:
            self.repository.update(
                proyek_id=proyek_id,
                nama=nama,
                lokasi=lokasi,
                status=status,
                keterangan=keterangan,
                tipe_proyek=tipe
            )
            return proyek_id
        else:
            return self.repository.insert(
                nama=nama,
                lokasi=lokasi,
                status=status,
                keterangan=keterangan,
                tipe_proyek=tipe
            )

    def delete_proyek(self, proyek_id: int) -> Tuple[bool, str]:
        if self.repository.is_referenced_in_pengiriman(proyek_id):
            return False, "Proyek tidak dapat dihapus karena memiliki riwayat pengiriman cor. Anda dapat mengubah statusnya menjadi 'selesai'."
        if self.repository.is_referenced_in_piutang(proyek_id):
            return False, "Proyek tidak dapat dihapus karena memiliki riwayat tagihan/piutang proyek."
        
        self.repository.delete(proyek_id)
        return True, "Proyek berhasil dihapus."

    def sync_all_status(self):
        self.repository.sync_all_status()
