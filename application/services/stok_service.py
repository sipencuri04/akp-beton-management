"""
AKP-HEIMA-BETON - Stok Service
Menangani aturan bisnis, validasi, dan alur stok masuk, pembuangan material, serta kartu stok.
"""

from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple, Callable
from infrastructure.database.repositories.stok_repository import StokRepository
from infrastructure.database.repositories.material_repository import MaterialRepository


class StokService:
    def __init__(self, repository: Optional[StokRepository] = None,
                 material_repository: Optional[MaterialRepository] = None,
                 on_recalculate_kas: Optional[Callable] = None):
        self.repository = repository or StokRepository()
        self.material_repository = material_repository or MaterialRepository()
        self.on_recalculate_kas = on_recalculate_kas

    # --------------------------------------------------------------------------
    # STOK MASUK / PENERIMAAN MATERIAL
    # --------------------------------------------------------------------------
    def tambah_stok_masuk(self, material_id: int, tanggal: str, jumlah: float,
                          no_plat: str = "", supplier: str = "", keterangan: str = "",
                          harga_satuan: float = 0.0, kategori_piutang: str = "kantor",
                          jatuh_tempo: str = "", tanggal_datang: Optional[str] = None) -> int:
        mat_row = self.material_repository.get_by_id(material_id)
        if not mat_row:
            raise ValueError("Material tidak ditemukan.")

        harga_satuan = float(harga_satuan or 0.0)
        total_biaya = max(0.0, jumlah * harga_satuan)
        pembayaran_semen_id = None
        clean_kat = "perusahaan" if str(kategori_piutang).strip().lower() == "perusahaan" else "kantor"
        kat_label = "Perusahaan" if clean_kat == "perusahaan" else "Kantor"
        clean_tgl_dtg = str(tanggal_datang).strip() if tanggal_datang and str(tanggal_datang).strip() not in ("", "None", "-") else None

        actual_jt = str(jatuh_tempo or "").strip()
        if not actual_jt:
            try:
                base_dt = datetime.strptime(tanggal, "%Y-%m-%d")
                actual_jt = (base_dt + timedelta(days=14)).strftime("%Y-%m-%d")
            except Exception:
                actual_jt = tanggal

        if total_biaya > 0:
            is_semen = (mat_row["kode"] == "MAT-SMN" or "semen" in mat_row["nama"].lower())
            if is_semen and mat_row["satuan"].lower() == "kg":
                jumlah_ton = (jumlah / 1000.0)
                harga_per_ton = (harga_satuan * 1000.0)
            else:
                jumlah_ton = jumlah
                harga_per_ton = harga_satuan
            
            no_do = f"DO-{mat_row['kode']}-{tanggal.replace('-', '')}-{int(jumlah_ton)}"
            supp_str = supplier.strip() or f"Supplier {mat_row['nama']}"
            ket_str = keterangan.strip() or f"Penerimaan {mat_row['nama']} (Piutang {kat_label})"

            pembayaran_semen_id = self.repository.insert_hutang_semen(
                no_do=no_do,
                supp_str=supp_str,
                tanggal=tanggal,
                clean_tgl_dtg=clean_tgl_dtg,
                jumlah_ton=jumlah_ton,
                harga_per_ton=harga_per_ton,
                total_biaya=total_biaya,
                ket_str=ket_str,
                clean_kat=clean_kat,
                material_id=material_id,
                actual_jt=actual_jt
            )

        stok_id = self.repository.insert_stok_masuk(
            material_id=material_id,
            tanggal=tanggal,
            jumlah=jumlah,
            no_plat=no_plat,
            supplier=supplier,
            harga_satuan=harga_satuan,
            total_biaya=total_biaya,
            pembayaran_semen_id=pembayaran_semen_id,
            keterangan=keterangan,
            kategori_piutang=clean_kat,
            jatuh_tempo=actual_jt,
            tanggal_datang=clean_tgl_dtg
        )

        if clean_tgl_dtg:
            self.repository.add_physical_stock(
                material_id=material_id,
                jumlah=jumlah,
                harga_beli=harga_satuan,
                tanggal=clean_tgl_dtg,
                supplier=supplier.strip() or "Supplier"
            )
            self.repository.sync_shared_stok_masuk_to_all_users(
                material_id=material_id,
                jumlah=jumlah,
                stok_masuk_id=stok_id,
                tanggal=clean_tgl_dtg
            )
        else:
            if harga_satuan > 0:
                self.repository.update_harga_terbaru_only(material_id, harga_satuan)

        return stok_id

    def hapus_stok_masuk(self, stok_id: int) -> Tuple[bool, str]:
        row = self.repository.get_stok_masuk_by_id(stok_id)
        if not row:
            return False, "Data stok masuk tidak ditemukan."

        mat_id = row["material_id"]
        qty = float(row["jumlah"] or 0)
        semen_id = row["pembayaran_semen_id"]
        prev_dtg = row["tanggal_datang"]
        was_arrived = bool(prev_dtg and str(prev_dtg).strip() not in ("", "None", "-"))

        self.repository.delete_stok_masuk(stok_id, semen_id)

        if was_arrived:
            self.repository.reduce_physical_stock(mat_id, qty)
            self.repository.rollback_shared_stok_masuk_from_all_users(mat_id, qty, stok_id)

        if self.on_recalculate_kas:
            self.on_recalculate_kas()

        return True, "Data stok masuk berhasil dihapus dan stok material telah disesuaikan."

    def set_stok_masuk_tanggal_datang(self, stok_masuk_id: int, tanggal_datang: str) -> Tuple[bool, str]:
        try:
            clean_dtg = str(tanggal_datang or "").strip()
            if not clean_dtg:
                return False, "Tanggal datang tidak boleh kosong."

            row = self.repository.get_stok_masuk_by_id(stok_masuk_id)
            if not row:
                return False, "Data stok masuk tidak ditemukan."

            mat_id = row["material_id"]
            qty = float(row["jumlah"] or 0)
            hrg_sat = float(row["harga_satuan"] or 0)
            supp = str(row["supplier"] or "Supplier")
            prev_dtg = row["tanggal_datang"]
            was_arrived = bool(prev_dtg and str(prev_dtg).strip() not in ("", "None", "-"))

            self.repository.update_stok_masuk_tanggal_datang(stok_masuk_id, clean_dtg)

            if not was_arrived:
                self.repository.add_physical_stock(
                    material_id=mat_id,
                    jumlah=qty,
                    harga_beli=hrg_sat,
                    tanggal=clean_dtg,
                    supplier=supp
                )
                self.repository.sync_shared_stok_masuk_to_all_users(
                    material_id=mat_id,
                    jumlah=qty,
                    stok_masuk_id=stok_masuk_id,
                    tanggal=clean_dtg
                )

            return True, "Tanggal datang berhasil disimpan dan stok material telah ditambahkan."
        except Exception as e:
            return False, str(e)

    def get_riwayat_stok_masuk(self, material_id: Optional[int] = None,
                               start_date: Optional[str] = None,
                               end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.get_riwayat_stok_masuk(material_id, start_date, end_date)

    def get_rekap_kartu_stok(self) -> List[Dict[str, Any]]:
        return self.repository.get_rekap_kartu_stok()

    # --------------------------------------------------------------------------
    # PEMBUANGAN MATERIAL (WASTE)
    # --------------------------------------------------------------------------
    def buang_material(self, material_id: int, jumlah: float, tanggal: str, alasan: str,
                       petugas: str = "", user_id: Optional[int] = None) -> Tuple[bool, str]:
        if jumlah <= 0:
            return False, "Jumlah material yang dibuang harus lebih dari 0."
        clean_tgl = str(tanggal or "").strip() or datetime.now().strftime("%Y-%m-%d")
        clean_alasan = str(alasan or "").strip() or "Material Rusak / Terbuang"
        clean_petugas = str(petugas or "").strip() or "-"

        mat = self.material_repository.get_by_id(material_id)
        if not mat:
            return False, "Material tidak ditemukan."

        satuan = mat["satuan"] or ""
        self.repository.insert_pembuangan(
            material_id=material_id,
            tanggal=clean_tgl,
            jumlah=jumlah,
            satuan=satuan,
            alasan=clean_alasan,
            petugas=clean_petugas,
            user_id=user_id
        )
        return True, f"Berhasil membuang {jumlah:g} {satuan} {mat['nama']} dari stok tanpa ada transaksi keuangan."

    def get_riwayat_pembuangan_material(self, material_id: Optional[int] = None,
                                         start_date: Optional[str] = None,
                                         end_date: Optional[str] = None) -> List[Dict[str, Any]]:
        return self.repository.get_riwayat_pembuangan(material_id, start_date, end_date)

    def hapus_pembuangan_material(self, pembuangan_id: int) -> Tuple[bool, str]:
        res = self.repository.delete_pembuangan(pembuangan_id)
        if not res:
            return False, "Data pembuangan tidak ditemukan."
        return True, "Catatan pembuangan berhasil dibatalkan dan stok telah dikembalikan."

    # --------------------------------------------------------------------------
    # INDIVIDUAL USER STOCK
    # --------------------------------------------------------------------------
    def init_user_stok_for_material(self, user_id: int, material_id: int, stok_awal: float = 0.0):
        self.repository.init_user_stok_for_material(user_id, material_id, stok_awal)

    def init_user_stok_for_all_materials(self, user_id: int):
        self.repository.init_user_stok_for_all_materials(user_id)

    def get_user_stok(self, user_id: int, material_id: int) -> float:
        return self.repository.get_user_stok(user_id, material_id)

    def get_all_user_stok(self, user_id: int) -> List[Dict[str, Any]]:
        return self.repository.get_all_user_stok(user_id)

    def reduce_user_stok(self, user_id: int, material_id: int, jumlah: float,
                         referensi_id: Optional[int] = None, keterangan: str = ""):
        self.repository.reduce_user_stok(user_id, material_id, jumlah, referensi_id, keterangan)

    def restore_user_stok(self, user_id: int, material_id: int, jumlah: float,
                          referensi_id: Optional[int] = None, keterangan: str = ""):
        self.repository.restore_user_stok(user_id, material_id, jumlah, referensi_id, keterangan)

    def get_user_stok_log(self, user_id: int, material_id: Optional[int] = None) -> List[Dict[str, Any]]:
        return self.repository.get_user_stok_log(user_id, material_id)
