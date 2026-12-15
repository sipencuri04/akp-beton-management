from typing import List, Dict, Any, Optional, Tuple
from infrastructure.database.repositories.kendaraan_repository import KendaraanRepository


class KendaraanService:
    """Service layer untuk manajemen armada kendaraan"""

    def __init__(self, kendaraan_repo: Optional[KendaraanRepository] = None):
        self.kendaraan_repo = kendaraan_repo or KendaraanRepository()

    def get_all_kendaraan(
        self,
        status: Optional[str] = None,
        search: Optional[str] = None,
        jenis: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        return self.kendaraan_repo.get_all(status=status, search=search, jenis=jenis)

    def get_kendaraan_by_id(self, kendaraan_id: int) -> Optional[Dict[str, Any]]:
        return self.kendaraan_repo.get_by_id(kendaraan_id)

    def get_kendaraan_by_plat(self, no_plat: str) -> Optional[Dict[str, Any]]:
        return self.kendaraan_repo.get_by_plat(no_plat)

    def save_kendaraan(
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
        return self.kendaraan_repo.save(
            no_plat=no_plat,
            nama_kendaraan=nama_kendaraan,
            jenis_kendaraan=jenis_kendaraan,
            kapasitas_m3=kapasitas_m3,
            driver_default=driver_default,
            status=status,
            keterangan_operasional=keterangan_operasional,
            catatan=catatan,
            kendaraan_id=kendaraan_id
        )

    def hapus_kendaraan(self, kendaraan_id: int) -> Tuple[bool, str]:
        return self.kendaraan_repo.delete(kendaraan_id)

    def update_status_operasional(
        self,
        kendaraan_id_or_plat,
        status: str,
        keterangan_operasional: str = ""
    ) -> bool:
        return self.kendaraan_repo.update_status_operasional(
            kendaraan_id_or_plat=kendaraan_id_or_plat,
            status=status,
            keterangan_operasional=keterangan_operasional
        )

    def get_rekap_status_kendaraan(self) -> Dict[str, int]:
        return self.kendaraan_repo.get_rekap_status()
