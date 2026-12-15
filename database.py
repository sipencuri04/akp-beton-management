import sqlite3
import sys
import os
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional, Tuple
from contextlib import contextmanager

# Import dari infrastructure layer
from infrastructure.database.connection import (
    get_connection,
    get_db_path,
    get_secure_appdata_dir,
    DB_FILENAME,
)
from infrastructure.database.schema import create_all_tables
from infrastructure.database.migrations import run_schema_migration as _run_schema_migration
from application.services.material_service import MaterialService
from application.services.stok_service import StokService
from application.services.proyek_service import ProyekService
from application.services.mutu_beton_service import MutuBetonService
from application.services.invoice_service import InvoiceService, sync_proyek_status_from_cursor
from application.services.produksi_service import ProduksiService
from application.services.keuangan_service import KeuanganService, recalculate_master_kas_balances
from application.services.kendaraan_service import KendaraanService
from application.services.user_service import UserService, hash_password, verify_password
from application.services.setting_service import SettingService, clear_all_transactions as _clear_all_transactions
from application.services.dashboard_service import DashboardService

_material_service = MaterialService()
_proyek_service = ProyekService()
_invoice_service = InvoiceService()
_produksi_service = ProduksiService()
_keuangan_service = KeuanganService()
_kendaraan_service = KendaraanService()
_user_service = UserService()
_setting_service = SettingService()
_dashboard_service = DashboardService(keuangan_service=_keuangan_service, produksi_service=_produksi_service)

def _recalc_kas_trigger():
    recalc_fn = globals().get('recalculate_master_kas_balances')
    if recalc_fn:
        with get_connection() as conn:
            cursor = conn.cursor()
            recalc_fn(cursor)
            conn.commit()

_stok_service = StokService(on_recalculate_kas=_recalc_kas_trigger)


def run_schema_migration(conn):
    """Menambahkan kolom dan tabel baru ke database yang sudah ada tanpa menghapus data lama"""
    recalc_fn = globals().get('recalculate_master_kas_balances')
    _run_schema_migration(conn, on_recalculate_kas=recalc_fn)


def init_db():
    """Inisialisasi semua tabel database jika belum ada"""
    with get_connection() as conn:
        cursor = conn.cursor()
        create_all_tables(cursor)
        conn.commit()
        run_schema_migration(conn)

    # Seed data default dan sinkronkan kode beton standar acuan
    seed_default_data()
    sinkronkan_kode_beton_standar()



# ==============================================================================
# TABEL KODE MUTU BETON STANDAR ACUAN (K-100 s.d K-400 & MORTAR)
# ==============================================================================
TABEL_KODE_BETON_STANDAR = {
    "K-100": {
        "nama": "Beton K-100 (fc' 7.4 MPa)",
        "keterangan": "Lantai kerja, rabat beton non-struktural",
        "harga_jual": 720000.0,
        "biaya_ops": 30000.0,
        "urutan": 1,
        "resep": {
            "Semen": 160.0,
            "Pasir": 893.0,
            "Split 1.2": 1027.0,
            "Air": 200.0,
        }
    },
    "K-175": {
        "nama": "Beton K-175 (fc' 14.5 MPa)",
        "keterangan": "Konstruksi ringan, jalan lingkungan, rabat beton",
        "harga_jual": 780000.0,
        "biaya_ops": 30000.0,
        "urutan": 2,
        "resep": {
            "Semen": 266.0,
            "Pasir": 760.0,
            "Split 1.2": 1029.0,
            "Air": 215.0,
        }
    },
    "K-200": {
        "nama": "Beton K-200 (fc' 16.9 MPa)",
        "keterangan": "Konstruksi ringan s.d sedang, jalan desa, plat lantai",
        "harga_jual": 800000.0,
        "biaya_ops": 30000.0,
        "urutan": 3,
        "resep": {
            "Semen": 292.0,
            "Pasir": 731.0,
            "Split 1.2": 1031.0,
            "Air": 215.0,
        }
    },
    "K-225": {
        "nama": "Beton K-225 (fc' 19.3 MPa)",
        "keterangan": "Struktural rumah bertingkat, kolom praktis, plat lantai",
        "harga_jual": 830000.0,
        "biaya_ops": 30000.0,
        "urutan": 4,
        "resep": {
            "Semen": 311.0,
            "Pasir": 698.0,
            "Split 1.2": 1047.0,
            "Air": 215.0,
        }
    },
    "K-250": {
        "nama": "Beton K-250 (fc' 21.4 MPa)",
        "keterangan": "Struktur standar SNI gedung & balok, jalan beton cor",
        "harga_jual": 860000.0,
        "biaya_ops": 30000.0,
        "urutan": 5,
        "resep": {
            "Semen": 360.0,
            "Pasir": 674.0,
            "Split 1.2": 1023.0,
            "Air": 215.0,
        }
    },
    "K-275": {
        "nama": "Beton K-275 (fc' 23.5 MPa)",
        "keterangan": "Struktur beban sedang-berat, jalan beton provinsi",
        "harga_jual": 890000.0,
        "biaya_ops": 30000.0,
        "urutan": 6,
        "resep": {
            "Semen": 371.0,
            "Pasir": 667.0,
            "Split 1.2": 1012.0,
            "Air": 215.0,
        }
    },
    "K-300": {
        "nama": "Beton K-300 (fc' 25.6 MPa)",
        "keterangan": "Konstruksi jembatan, jalan raya utama, lantai gudang heavy duty",
        "harga_jual": 930000.0,
        "biaya_ops": 30000.0,
        "urutan": 7,
        "resep": {
            "Semen": 381.0,
            "Pasir": 659.0,
            "Split 1.2": 1001.0,
            "Air": 215.0,
        }
    },
    "K-350": {
        "nama": "Beton K-350 (fc' 29.8 MPa)",
        "keterangan": "Pondasi tiang pancang, gelagar jembatan, bendungan",
        "harga_jual": 990000.0,
        "biaya_ops": 30000.0,
        "urutan": 8,
        "resep": {
            "Semen": 395.0,
            "Pasir": 650.0,
            "Split 1.2": 995.0,
            "Air": 215.0,
        }
    },
    "K-400": {
        "nama": "Beton K-400",
        "keterangan": "Struktur mutu tinggi khusus / precast heavy duty",
        "harga_jual": 1050000.0,
        "biaya_ops": 30000.0,
        "urutan": 9,
        "resep": {
            "Semen": 400.0,
            "Pasir": 645.0,
            "Split 1.2": 990.0,
            "Air": 215.0,
        }
    },
    "mortar": {
        "nama": "Mortar / Semen Pasir",
        "keterangan": "Campuran standar mortar pengikat",
        "harga_jual": 650000.0,
        "biaya_ops": 25000.0,
        "urutan": 10,
        "resep": {
            "Semen": 125.0,
            "Pasir": 1150.0,
            "Air": 200.0,
        }
    }
}

_mutu_beton_service = MutuBetonService(
    preview_kebutuhan_fn=lambda mid, vol: globals().get('preview_kebutuhan_material')(mid, vol) if globals().get('preview_kebutuhan_material') else [],
    tabel_standar=TABEL_KODE_BETON_STANDAR
)

def get_tabel_kode_beton_standar() -> Dict[str, Any]:
    """Mengembalikan data master tabel kode beton standar acuan"""
    return TABEL_KODE_BETON_STANDAR


def sinkronkan_kode_beton_standar(force: bool = False) -> Tuple[int, int]:
    """
    Sinkronisasi database dengan Tabel Kode Beton Standar Acuan (K-100 s.d K-400 & mortar).
    Membuat atau memperbarui mutu beton beserta takaran resep per 1 m3 untuk Semen, Pasir, Split 1.2, dan Air.
    """
    with get_connection() as conn:
        cursor = conn.cursor()
        
        # 1. Pastikan seluruh material standar sudah terdaftar beserta harga beli awal wajar
        default_materials = [
            ("MAT-SMN", "Semen", "kg", 0, 5000, 1150.0, "Semen Portland / PCC"),
            ("MAT-PSR", "Pasir", "kg", 0, 10000, 150.0, "Pasir cor"),
            ("MAT-SP12", "Split 1.2", "kg", 0, 10000, 160.0, "Agregat kasar ukuran 10-20mm"),
            ("MAT-SP11", "Split 1.1", "kg", 0, 5000, 170.0, "Agregat kasar ukuran 5-10mm"),
            ("MAT-SLR", "Solar", "liter", 0, 500, 14500.0, "Bahan bakar operasional genset/loader"),
            ("MAT-AIR", "Air", "liter", 0, 0, 10.0, "Air campuran beton"),
            ("MAT-ADMIX", "Admixture", "liter", 0, 50, 22000.0, "Cairan aditif pengeras / retarder")
        ]
        for kode, nama, satuan, stok_awal, stok_min, hrg_beli, ket in default_materials:
            cursor.execute("SELECT id, harga_beli_terbaru FROM material WHERE nama = ? OR kode = ?", (nama, kode))
            row = cursor.fetchone()
            if not row:
                cursor.execute("""
                INSERT INTO material (kode, nama, satuan, stok_saat_ini, stok_minimum, harga_beli_terbaru, keterangan)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (kode, nama, satuan, stok_awal, stok_min, hrg_beli, ket))
                mat_id = cursor.lastrowid
                # Tambah ke histori
                cursor.execute("""
                INSERT INTO material_harga_histori (material_id, tanggal, harga_beli, keterangan)
                VALUES (?, ?, ?, ?)
                """, (mat_id, datetime.now().strftime("%Y-%m-%d"), hrg_beli, "Harga Standar Awal"))
            elif row["harga_beli_terbaru"] is None or row["harga_beli_terbaru"] <= 0:
                cursor.execute("UPDATE material SET harga_beli_terbaru = ? WHERE id = ?", (hrg_beli, row["id"]))

        # 2. Ambil peta ID material
        cursor.execute("SELECT id, nama FROM material")
        mat_map = {row["nama"]: row["id"] for row in cursor.fetchall()}
        
        mutu_count = 0
        resep_count = 0

        # 3. Sinkronkan Mutu Beton & Resep
        for kode, data in TABEL_KODE_BETON_STANDAR.items():
            cursor.execute("SELECT id, harga_jual_per_m3, biaya_operasional_per_m3 FROM mutu_beton WHERE kode = ?", (kode,))
            row = cursor.fetchone()
            if row:
                mutu_id = row["id"]
                # Pertahankan harga jual dan biaya operasional kustom jika sudah ada
                h_jual = row["harga_jual_per_m3"] if (row["harga_jual_per_m3"] is not None and float(row["harga_jual_per_m3"]) > 0) else data["harga_jual"]
                b_ops = row["biaya_operasional_per_m3"] if (row["biaya_operasional_per_m3"] is not None) else data["biaya_ops"]
                cursor.execute("""
                UPDATE mutu_beton 
                SET nama = ?, keterangan = ?, harga_jual_per_m3 = ?, biaya_operasional_per_m3 = ? 
                WHERE id = ?
                """, (data["nama"], data["keterangan"], h_jual, b_ops, mutu_id))
            else:
                cursor.execute("""
                INSERT INTO mutu_beton (kode, nama, keterangan, harga_jual_per_m3, biaya_operasional_per_m3) 
                VALUES (?, ?, ?, ?, ?)
                """, (kode, data["nama"], data["keterangan"], data["harga_jual"], data["biaya_ops"]))
                mutu_id = cursor.lastrowid
            
            mutu_count += 1

            # Update atau refresh resep standar jika resep kosong
            cursor.execute("SELECT COUNT(*) FROM mutu_beton_resep WHERE mutu_beton_id = ?", (mutu_id,))
            if cursor.fetchone()[0] == 0 or force:
                if force:
                    cursor.execute("DELETE FROM mutu_beton_resep WHERE mutu_beton_id = ?", (mutu_id,))
                for mat_nama, qty in data["resep"].items():
                    if mat_nama in mat_map:
                        mat_id = mat_map[mat_nama]
                        cursor.execute("""
                        INSERT INTO mutu_beton_resep (mutu_beton_id, material_id, jumlah_per_m3)
                        VALUES (?, ?, ?)
                        """, (mutu_id, mat_id, float(qty)))
                        resep_count += 1

        conn.commit()
        return mutu_count, resep_count

def hitung_komposisi_beton(kode_mutu: str, volume_m3: float) -> Dict[str, Any]:
    return _mutu_beton_service.hitung_komposisi_beton(kode_mutu, volume_m3)


def seed_default_data():
    """Mengisi data awal standar proyek dan pengaturan jika database baru dibuat"""
    with get_connection() as conn:
        cursor = conn.cursor()

        # Cek apakah proyek sudah ada
        cursor.execute("SELECT COUNT(*) FROM proyek")
        if cursor.fetchone()[0] == 0:
            default_proyek = [
                ("Proyek Pelebaran Jembatan", "Jembatan", "aktif", "Pekerjaan pelebaran jembatan utama"),
                ("Proyek Pelebaran Windusari", "Windusari", "aktif", "Pekerjaan jalan & saluran Windusari"),
                ("Proyek Pelebaran Puring", "Puring", "aktif", "Pelebaran jalan area Puring"),
                ("Proyek Pelebaran Polres", "Polres", "aktif", "Pembangunan & pengecoran area Polres")
            ]
            cursor.executemany("""
            INSERT INTO proyek (nama, lokasi, status, keterangan)
            VALUES (?, ?, ?, ?)
            """, default_proyek)

        # Inisialisasi Pengaturan Aplikasi
        default_settings = [
            ("nama_perusahaan", "AKP BATCHING PLANT"),
            ("alamat_perusahaan", "Jl. Raya Batching Plant AKP, Jawa Tengah"),
            ("telepon_perusahaan", "0812-3456-7890"),
            ("pj_lapangan", "Operator / Penanggung Jawab Batching Plant")
        ]
        cursor.executemany("""
        INSERT OR IGNORE INTO pengaturan (kunci, nilai) VALUES (?, ?)
        """, default_settings)

        # Inisialisasi Armada Kendaraan Default
        cursor.execute("SELECT COUNT(*) FROM kendaraan")
        if cursor.fetchone()[0] == 0:
            default_kendaraan = [
                ("AA 8456 CB", "Truk Mixer TM-01", "Truk Mixer", 7.0, "Slamet Riyadi", "tersedia", "", "Kapasitas 7 m³ Hino 500"),
                ("AA 8990 BB", "Truk Mixer TM-02", "Truk Mixer", 7.0, "Joko Susilo", "tersedia", "", "Kapasitas 7 m³ Isuzu Giga"),
                ("AA 8123 AB", "Dump Truck DT-01", "Dump Truck", 10.0, "Supriyanto", "tersedia", "", "Dump truck pengangkut agregat pasir & split"),
                ("AA 9012 CB", "Wheel Loader L-01", "Wheel Loader", 1.8, "Agus Prasetyo", "tersedia", "", "Alat muat pasir & split ke batching plant")
            ]
            cursor.executemany("""
            INSERT INTO kendaraan (no_plat, nama_kendaraan, jenis_kendaraan, kapasitas_m3, driver_default, status, keterangan_operasional, catatan)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, default_kendaraan)

        conn.commit()


# ==============================================================================
# MATERIAL & HARGA CRUD & SERVICES
# ==============================================================================

def get_all_materials() -> List[Dict[str, Any]]:
    return _material_service.get_all()

def get_material_by_id(mat_id: int) -> Optional[Dict[str, Any]]:
    return _material_service.get_by_id(mat_id)

def save_material(kode: str, nama: str, satuan: str, stok_minimum: float = 0, 
                  harga_beli_terbaru: float = 0, keterangan: str = "", mat_id: Optional[int] = None,
                  stok_awal: float = 0.0) -> int:
    return _material_service.save_material(
        kode=kode, nama=nama, satuan=satuan, stok_minimum=stok_minimum,
        harga_beli_terbaru=harga_beli_terbaru, keterangan=keterangan, mat_id=mat_id,
        stok_awal=stok_awal
    )

def delete_material(mat_id: int) -> Tuple[bool, str]:
    return _material_service.delete_material(mat_id)

def update_material_price(material_id: int, harga_beli: float, tanggal: Optional[str] = None, keterangan: str = "") -> bool:
    return _material_service.update_material_price(material_id, harga_beli, tanggal, keterangan)

def get_material_price_history(material_id: int) -> List[Dict[str, Any]]:
    return _material_service.get_material_price_history(material_id)


# ==============================================================================
# PEMBUANGAN MATERIAL SERVICES (WASTE / RUSAK - TANPA KEUANGAN)
# ==============================================================================

def buang_material(material_id: int, jumlah: float, tanggal: str, alasan: str, 
                   petugas: str = "", user_id: Optional[int] = None) -> Tuple[bool, str]:
    return _stok_service.buang_material(material_id, jumlah, tanggal, alasan, petugas, user_id)


def get_riwayat_pembuangan_material(material_id: Optional[int] = None, 
                                     start_date: Optional[str] = None, 
                                     end_date: Optional[str] = None) -> List[Dict[str, Any]]:
    return _stok_service.get_riwayat_pembuangan_material(material_id, start_date, end_date)


def hapus_pembuangan_material(pembuangan_id: int) -> Tuple[bool, str]:
    return _stok_service.hapus_pembuangan_material(pembuangan_id)



def catat_pemakaian_solar_operasional(tanggal: str, jumlah_liter: float, peruntukan: str, 
                                      petugas: str, keterangan: str = "", 
                                      user_id: Optional[int] = None) -> Tuple[bool, str]:
    """
    Mencatat pengeluaran/pemakaian solar untuk keperluan operasional non-pengiriman
    (Genset Batching Plant, Wheel Loader, Concrete Pump, Mobil Operasional, Cuci/Maintenance, dll).
    Mengurangi stok fisik Solar PT secara otomatis tanpa transaksi keuangan kas.
    """
    mat_solar = get_solar_material()
    if not mat_solar:
        return False, "Master data material Solar (MAT-SLR) tidak ditemukan."
    
    clean_peruntukan = str(peruntukan or "Lain-lain").strip()
    clean_ket = str(keterangan or "").strip()
    alasan_lengkap = f"[{clean_peruntukan}] {clean_ket}".strip() if clean_ket else f"[{clean_peruntukan}]"
    
    return buang_material(
        material_id=mat_solar["id"],
        tanggal=tanggal,
        jumlah=jumlah_liter,
        alasan=alasan_lengkap,
        petugas=petugas,
        user_id=user_id
    )

def get_riwayat_pemakaian_solar_operasional(start_date: Optional[str] = None, 
                                            end_date: Optional[str] = None) -> List[Dict[str, Any]]:
    """Mengambil riwayat data pemakaian solar non-pengiriman"""
    mat_solar = get_solar_material()
    if not mat_solar:
        return []
    return get_riwayat_pembuangan_material(material_id=mat_solar["id"], start_date=start_date, end_date=end_date)

def hapus_pemakaian_solar_operasional(pemakaian_id: int) -> Tuple[bool, str]:
    """Membatalkan pemakaian solar dan mengembalikan stok fisik Solar PT"""
    return hapus_pembuangan_material(pemakaian_id)



# ==============================================================================
# PROYEK CRUD & SERVICES
def _sync_all_proyek_status_cursor(cursor):
    _proyek_service.repository.sync_all_proyek_status_from_cursor(cursor)


def get_all_proyek(only_active: bool = False, tipe_proyek: Optional[str] = None) -> List[Dict[str, Any]]:
    return _proyek_service.get_all(only_active=only_active, tipe_proyek=tipe_proyek)


def save_proyek(nama: str, lokasi: str, status: str = "aktif", keterangan: str = "", proyek_id: Optional[int] = None, tipe_proyek: str = "luar") -> int:
    return _proyek_service.save_proyek(nama, lokasi, status, keterangan, proyek_id, tipe_proyek)


def delete_proyek(proyek_id: int) -> Tuple[bool, str]:
    return _proyek_service.delete_proyek(proyek_id)



# ==============================================================================
# KENDARAAN & ARMADA OPERASIONAL CRUD & SERVICES (FACADE DELEGATION)
# ==============================================================================

def get_all_kendaraan(status: Optional[str] = None, search: Optional[str] = None, 
                      jenis: Optional[str] = None) -> List[Dict[str, Any]]:
    return _kendaraan_service.get_all_kendaraan(status=status, search=search, jenis=jenis)

def get_kendaraan_by_id(kendaraan_id: int) -> Optional[Dict[str, Any]]:
    return _kendaraan_service.get_kendaraan_by_id(kendaraan_id)

def get_kendaraan_by_plat(no_plat: str) -> Optional[Dict[str, Any]]:
    return _kendaraan_service.get_kendaraan_by_plat(no_plat)

def save_kendaraan(no_plat: str, nama_kendaraan: str = "", jenis_kendaraan: str = "Truk Mixer",
                   kapasitas_m3: float = 0.0, driver_default: str = "", status: str = "tersedia",
                   keterangan_operasional: str = "", catatan: str = "", 
                   kendaraan_id: Optional[int] = None) -> int:
    return _kendaraan_service.save_kendaraan(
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

def hapus_kendaraan(kendaraan_id: int) -> Tuple[bool, str]:
    return _kendaraan_service.hapus_kendaraan(kendaraan_id)

def update_status_operasional_kendaraan(kendaraan_id_or_plat, status: str, 
                                       keterangan_operasional: str = "") -> bool:
    return _kendaraan_service.update_status_operasional(
        kendaraan_id_or_plat=kendaraan_id_or_plat,
        status=status,
        keterangan_operasional=keterangan_operasional
    )

def get_rekap_status_kendaraan() -> Dict[str, int]:
    return _kendaraan_service.get_rekap_status_kendaraan()



# ==============================================================================
# MUTU BETON, RESEP, HPP & HARGA JUAL SERVICES
# ==============================================================================

def get_all_mutu_beton() -> List[Dict[str, Any]]:
    return _mutu_beton_service.get_all()


def get_resep_by_mutu_id(mutu_id: int) -> List[Dict[str, Any]]:
    return _mutu_beton_service.get_resep_by_mutu_id(mutu_id)


def calculate_mutu_hpp_from_cursor(cursor, mutu_id: int, biaya_ops: float = 0.0) -> Dict[str, Any]:
    return _mutu_beton_service.calculate_mutu_hpp(mutu_id)


def calculate_mutu_hpp(mutu_id: int) -> Dict[str, Any]:
    return _mutu_beton_service.calculate_mutu_hpp(mutu_id)


def save_mutu_beton_with_resep(kode: str, nama: str, keterangan: str, 
                               resep_items: List[Dict[str, Any]], 
                               harga_jual_per_m3: float = 0, 
                               biaya_operasional_per_m3: float = 0,
                               mutu_id: Optional[int] = None) -> int:
    return _mutu_beton_service.save_mutu_beton_with_resep(
        kode=kode, nama=nama, keterangan=keterangan, resep_items=resep_items,
        harga_jual_per_m3=harga_jual_per_m3, biaya_operasional_per_m3=biaya_operasional_per_m3,
        mutu_id=mutu_id
    )


def delete_mutu_beton(mutu_id: int) -> Tuple[bool, str]:
    return _mutu_beton_service.delete_mutu_beton(mutu_id)



# ==============================================================================
# INDIVIDUAL STOCK PER USER SERVICES
# ==============================================================================

def init_user_stok_for_material(user_id: int, material_id: int, stok_awal: float = 0.0):
    return _stok_service.init_user_stok_for_material(user_id, material_id, stok_awal)


def init_user_stok_for_all_materials(user_id: int):
    return _stok_service.init_user_stok_for_all_materials(user_id)


def get_user_stok(user_id: int, material_id: int) -> float:
    return _stok_service.get_user_stok(user_id, material_id)


def get_all_user_stok(user_id: int) -> List[Dict[str, Any]]:
    return _stok_service.get_all_user_stok(user_id)


def _sync_shared_stok_masuk_to_all_users(cursor, material_id: int, jumlah: float, stok_masuk_id: int, tanggal: str):
    _stok_service.repository.sync_shared_stok_masuk_to_all_users(material_id, jumlah, stok_masuk_id, tanggal)


def _rollback_shared_stok_masuk_from_all_users(cursor, material_id: int, jumlah: float, stok_masuk_id: int):
    _stok_service.repository.rollback_shared_stok_masuk_from_all_users(material_id, jumlah, stok_masuk_id)


def reduce_user_stok(user_id: int, material_id: int, jumlah: float, referensi_id: int = None, keterangan: str = ""):
    return _stok_service.reduce_user_stok(user_id, material_id, jumlah, referensi_id, keterangan)


def restore_user_stok(user_id: int, material_id: int, jumlah: float, referensi_id: int = None, keterangan: str = ""):
    return _stok_service.restore_user_stok(user_id, material_id, jumlah, referensi_id, keterangan)


def get_user_stok_log(user_id: int, material_id: Optional[int] = None) -> List[Dict[str, Any]]:
    return _stok_service.get_user_stok_log(user_id, material_id)


# ==============================================================================
# STOK MATERIAL & PENERIMAAN BARANG SERVICES (POS FLOW)
# ==============================================================================

def tambah_stok_masuk(material_id: int, tanggal: str, jumlah: float, 
                      no_plat: str = "", supplier: str = "", keterangan: str = "", 
                      harga_satuan: float = 0.0, kategori_piutang: str = "kantor",
                      jatuh_tempo: str = "", tanggal_datang: Optional[str] = None) -> int:
    return _stok_service.tambah_stok_masuk(
        material_id=material_id,
        tanggal=tanggal,
        jumlah=jumlah,
        no_plat=no_plat,
        supplier=supplier,
        keterangan=keterangan,
        harga_satuan=harga_satuan,
        kategori_piutang=kategori_piutang,
        jatuh_tempo=jatuh_tempo,
        tanggal_datang=tanggal_datang
    )


def hapus_stok_masuk(stok_id: int) -> Tuple[bool, str]:
    return _stok_service.hapus_stok_masuk(stok_id)


def set_stok_masuk_tanggal_datang(stok_masuk_id: int, tanggal_datang: str) -> Tuple[bool, str]:
    return _stok_service.set_stok_masuk_tanggal_datang(stok_masuk_id, tanggal_datang)


def get_riwayat_stok_masuk(material_id: Optional[int] = None, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
    return _stok_service.get_riwayat_stok_masuk(material_id, start_date, end_date)


def get_rekap_kartu_stok() -> List[Dict[str, Any]]:
    return _stok_service.get_rekap_kartu_stok()


# ==============================================================================
# INVOICE, PRODUKSI & PENGIRIMAN SERVICES (WORKFLOW INVOICE -> REALISASI KIRIM)
# ==============================================================================

def sync_all_proyek_status() -> None:
    _proyek_service.sync_all_status()



def _sync_proyek_status_from_cursor(cursor, proyek_id: int):
    sync_proyek_status_from_cursor(cursor, proyek_id)


def generate_next_invoice_no(tanggal: Optional[str] = None) -> str:
    """Generate nomor invoice otomatis dengan format INV-YYYYMMDD-001"""
    return _invoice_service.generate_next_invoice_no(tanggal)


def buat_invoice(no_invoice: str, tanggal: str, proyek_id: int, mutu_beton_id: int, 
                 volume_total: float, harga_per_m3: float, keterangan: str = "", 
                 user_id: Optional[int] = None) -> Tuple[bool, str, Optional[int]]:
    return _invoice_service.buat_invoice(
        no_invoice=no_invoice,
        tanggal=tanggal,
        proyek_id=proyek_id,
        mutu_beton_id=mutu_beton_id,
        volume_total=volume_total,
        harga_per_m3=harga_per_m3,
        keterangan=keterangan,
        user_id=user_id
    )


def get_active_invoices(proyek_id: Optional[int] = None) -> List[Dict[str, Any]]:
    return _invoice_service.get_active_invoices(proyek_id)


def get_all_invoices(proyek_id: Optional[int] = None, status: Optional[str] = None, search: Optional[str] = None) -> List[Dict[str, Any]]:
    return _invoice_service.get_all_invoices(proyek_id, status, search)


def get_invoice_by_id(invoice_id: int) -> Optional[Dict[str, Any]]:
    return _invoice_service.get_invoice_by_id(invoice_id)


def update_total_volume_invoice(
    proyek_id: Optional[int] = None, 
    invoice_id: Optional[int] = None, 
    new_volume: float = 0.0, 
    keterangan: str = "",
    user_id: Optional[int] = None
) -> Tuple[bool, str, Optional[int]]:
    return _invoice_service.update_total_volume_invoice(
        proyek_id=proyek_id,
        invoice_id=invoice_id,
        new_volume=new_volume,
        keterangan=keterangan,
        user_id=user_id
    )


def get_rincian_kiriman_proyek_detail(proyek_id: Optional[int] = None, invoice_id: Optional[int] = None, pengiriman_id: Optional[int] = None) -> Dict[str, Any]:
    return _invoice_service.get_rincian_kiriman_proyek_detail(
        proyek_id=proyek_id,
        invoice_id=invoice_id,
        pengiriman_id=pengiriman_id
    )


def get_solar_material() -> Optional[Dict[str, Any]]:
    """Mencari data master material Solar / BBM di database"""
    return _material_service.get_solar_material()


def get_stok_solar() -> float:
    """Mengambil sisa stok fisik Solar (Liter) saat ini di gudang/tangki"""
    mat = get_solar_material()
    return float(mat.get("stok_saat_ini") or 0) if mat else 0.0


def catat_pengeluaran_bbm_keseluruhan(tanggal: str, liter: float = 0.0, keterangan: str = "",
                                      nominal: float = 0.0, harga_per_liter: float = 0.0,
                                      kendaraan_id = None, no_plat: str = "",
                                      user_id = None):
    return _produksi_service.catat_pengeluaran_bbm_keseluruhan(
        tanggal=tanggal,
        liter=liter,
        keterangan=keterangan,
        nominal=nominal,
        harga_per_liter=harga_per_liter,
        kendaraan_id=kendaraan_id,
        no_plat=no_plat,
        user_id=user_id
    )


def preview_kebutuhan_material(mutu_beton_id: int, volume_m3: float, user_id: Optional[int] = None) -> List[Dict[str, Any]]:
    return _produksi_service.preview_kebutuhan_material(mutu_beton_id, volume_m3, user_id)


def simpan_pengiriman(tanggal: str, mutu_beton_id: int, volume_m3: float, proyek_id: int, 
                      tujuan_pengiriman: str = "", no_surat_jalan: str = "", no_plat_truk: str = "",
                      driver: str = "", catatan: str = "", harga_jual_kustom: Optional[float] = None,
                      user_id: Optional[int] = None, hide_harga_sj: int = 0,
                      kendaraan_id: Optional[int] = None,
                      invoice_id: Optional[int] = None) -> Tuple[bool, str, Optional[int]]:
    return _produksi_service.simpan_pengiriman(
        tanggal=tanggal,
        mutu_beton_id=mutu_beton_id,
        volume_m3=volume_m3,
        proyek_id=proyek_id,
        tujuan_pengiriman=tujuan_pengiriman,
        no_surat_jalan=no_surat_jalan,
        no_plat_truk=no_plat_truk,
        driver=driver,
        catatan=catatan,
        harga_jual_kustom=harga_jual_kustom,
        user_id=user_id,
        hide_harga_sj=hide_harga_sj,
        kendaraan_id=kendaraan_id,
        invoice_id=invoice_id
    )


def hapus_pengiriman(pengiriman_id: int, user_id: Optional[int] = None) -> Tuple[bool, str]:
    return _produksi_service.hapus_pengiriman(pengiriman_id, user_id)


def update_pengiriman_trip(
    pengiriman_id: int,
    tanggal: str,
    no_surat_jalan: str,
    mutu_beton_id: int,
    volume_m3: float,
    no_plat_truk: str = "",
    driver: str = "",
    catatan: str = "",
    user_id: Optional[int] = None
) -> Tuple[bool, str]:
    return _produksi_service.update_pengiriman_trip(
        pengiriman_id=pengiriman_id,
        tanggal=tanggal,
        no_surat_jalan=no_surat_jalan,
        mutu_beton_id=mutu_beton_id,
        volume_m3=volume_m3,
        no_plat_truk=no_plat_truk,
        driver=driver,
        catatan=catatan,
        user_id=user_id
    )


def get_riwayat_pengiriman(start_date: Optional[str] = None, end_date: Optional[str] = None, 
                           proyek_id: Optional[int] = None, mutu_id: Optional[int] = None,
                           search: Optional[str] = None,
                           status_bbm: Optional[str] = None) -> List[Dict[str, Any]]:
    return _produksi_service.get_riwayat_pengiriman(
        start_date=start_date,
        end_date=end_date,
        proyek_id=proyek_id,
        mutu_id=mutu_id,
        search=search,
        status_bbm=status_bbm
    )


def get_riwayat_pengiriman_grouped(start_date: Optional[str] = None, end_date: Optional[str] = None, 
                                   proyek_id: Optional[int] = None, mutu_id: Optional[int] = None,
                                   search: Optional[str] = None) -> List[Dict[str, Any]]:
    return _produksi_service.get_riwayat_pengiriman_grouped(
        start_date=start_date,
        end_date=end_date,
        proyek_id=proyek_id,
        mutu_id=mutu_id,
        search=search
    )


def hapus_riwayat_proyek_group(proyek_id: Optional[int] = None, invoice_id: Optional[int] = None, 
                               user_id: Optional[int] = None) -> Tuple[bool, str]:
    return _produksi_service.hapus_riwayat_proyek_group(
        proyek_id=proyek_id,
        invoice_id=invoice_id,
        user_id=user_id
    )


def get_pengiriman_detail_by_id(pengiriman_id: int) -> List[Dict[str, Any]]:
    return _produksi_service.get_pengiriman_detail_by_id(pengiriman_id)


# ==============================================================================
# PILAR 1: KEUANGAN - HUTANG & PEMBAYARAN SEMEN SUPPLIER
# ==============================================================================

def catat_order_semen(tanggal_order: str, tanggal_datang: str, jumlah_ton: float, 
                      harga_per_ton: float, supplier: str = "", no_order: str = "", 
                      keterangan: str = "", kategori_piutang: str = "kantor", material_id: Optional[int] = None,
                      jatuh_tempo: str = "") -> int:
    return _keuangan_service.catat_order_semen(
        tanggal_order=tanggal_order,
        tanggal_datang=tanggal_datang,
        jumlah_ton=jumlah_ton,
        harga_per_ton=harga_per_ton,
        supplier=supplier,
        no_order=no_order,
        keterangan=keterangan,
        kategori_piutang=kategori_piutang,
        material_id=material_id,
        jatuh_tempo=jatuh_tempo
    )


def catat_cicilan_semen(pembayaran_semen_id: Optional[int], tanggal: str, nominal: float, 
                        metode: str = "Transfer", keterangan: str = "") -> int:
    return _keuangan_service.catat_cicilan_semen(
        pembayaran_semen_id=pembayaran_semen_id,
        tanggal=tanggal,
        nominal=nominal,
        metode=metode,
        keterangan=keterangan
    )


def hapus_order_semen(order_id: int, mode: str = "permanen") -> Tuple[bool, str]:
    return _keuangan_service.hapus_order_semen(order_id, mode)


def hapus_cicilan_semen(cicilan_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
    return _keuangan_service.hapus_cicilan_semen(cicilan_id, mode)


def get_pembayaran_semen_list(kategori_piutang: Optional[str] = None, search: Optional[str] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_pembayaran_semen_list(kategori_piutang, search)


def get_cicilan_semen_list(order_id: Optional[int] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_cicilan_semen_list(order_id)


def get_ringkasan_hutang_semen(kategori_piutang: Optional[str] = None) -> Dict[str, float]:
    return _keuangan_service.get_ringkasan_hutang_semen(kategori_piutang)



# ==============================================================================
# PILAR 2: KEUANGAN - PIUTANG & PEMBAYARAN PROYEK KLIEN
# ==============================================================================

def catat_piutang_proyek_manual(proyek_id: int, tanggal: str, total_tagihan: float, 
                                no_surat_jalan: str = "", mutu_beton_kode: str = "", 
                                volume_m3: float = 0.0, harga_satuan_m3: float = 0.0, keterangan: str = "") -> int:
    return _keuangan_service.catat_piutang_proyek_manual(
        proyek_id=proyek_id,
        tanggal=tanggal,
        total_tagihan=total_tagihan,
        no_surat_jalan=no_surat_jalan,
        mutu_beton_kode=mutu_beton_kode,
        volume_m3=volume_m3,
        harga_satuan_m3=harga_satuan_m3,
        keterangan=keterangan
    )


def catat_pembayaran_proyek(proyek_id: int, tanggal: str, nominal: float, 
                            metode: str = "Transfer Bank", nomor_bukti: str = "", keterangan: str = "") -> int:
    return _keuangan_service.catat_pembayaran_proyek(
        proyek_id=proyek_id,
        tanggal=tanggal,
        nominal=nominal,
        metode=metode,
        nomor_bukti=nomor_bukti,
        keterangan=keterangan
    )


def hapus_piutang_proyek(piutang_id: int) -> Tuple[bool, str]:
    return _keuangan_service.hapus_piutang_proyek(piutang_id)


def hapus_pembayaran_proyek(pembayaran_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
    return _keuangan_service.hapus_pembayaran_proyek(pembayaran_id, mode)


def get_proyek_piutang_list(proyek_id: Optional[int] = None, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_proyek_piutang_list(proyek_id, start_date, end_date)


def get_proyek_pembayaran_list(proyek_id: Optional[int] = None, start_date: Optional[str] = None, end_date: Optional[str] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_proyek_pembayaran_list(proyek_id, start_date, end_date)


# Aliases
get_piutang_by_proyek = get_proyek_piutang_list
get_pembayaran_by_proyek = get_proyek_pembayaran_list


def get_rekap_saldo_per_proyek(tipe_proyek: Optional[str] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_rekap_saldo_per_proyek(tipe_proyek)


def get_ringkasan_piutang_proyek() -> Dict[str, float]:
    return _keuangan_service.get_ringkasan_piutang_proyek()



# ==============================================================================
# ==============================================================================
# PILAR 3: KEUANGAN - KAS KANTOR HARIAN (STANDALONE / SALDO MANDIRI & FITUR MODAL)
# ==============================================================================

def catat_kas_kantor(tanggal: str, nominal: Any = 0.0, kategori: str = "Operasional", 
                     nomor_nota: str = "", penerima_toko: str = "", 
                     keterangan: str = "", lampiran_foto: str = "",
                     kendaraan_id: Optional[int] = None,
                     driver: Optional[str] = None,
                     proyek_id: Optional[int] = None,
                     pengiriman_id: Optional[int] = None,
                     jenis_transaksi: str = "Pengeluaran") -> int:
    return _keuangan_service.catat_kas_kantor(
        tanggal=tanggal,
        nominal=nominal,
        kategori=kategori,
        nomor_nota=nomor_nota,
        penerima_toko=penerima_toko,
        keterangan=keterangan,
        lampiran_foto=lampiran_foto,
        kendaraan_id=kendaraan_id,
        driver=driver,
        proyek_id=proyek_id,
        pengiriman_id=pengiriman_id,
        jenis_transaksi=jenis_transaksi
    )


def catat_modal_kas_kantor(tanggal: str, nominal: float, kategori: str = "Modal Kas Kantor",
                           sumber_dana: str = "", nomor_nota: str = "", keterangan: str = "") -> int:
    return _keuangan_service.catat_modal_kas_kantor(
        tanggal=tanggal,
        nominal=nominal,
        kategori=kategori,
        sumber_dana=sumber_dana,
        nomor_nota=nomor_nota,
        keterangan=keterangan
    )


def update_kas_kantor(kas_kantor_id: int, tanggal: str, nominal: float, kategori: str = "Operasional",
                      nomor_nota: str = "", penerima_toko: str = "", keterangan: str = "",
                      lampiran_foto: str = "", kendaraan_id: Optional[int] = None,
                      driver: Optional[str] = None, proyek_id: Optional[int] = None,
                      pengiriman_id: Optional[int] = None,
                      jenis_transaksi: Optional[str] = None) -> bool:
    return _keuangan_service.update_kas_kantor(
        kas_kantor_id=kas_kantor_id,
        tanggal=tanggal,
        nominal=nominal,
        kategori=kategori,
        nomor_nota=nomor_nota,
        penerima_toko=penerima_toko,
        keterangan=keterangan,
        lampiran_foto=lampiran_foto,
        kendaraan_id=kendaraan_id,
        driver=driver,
        proyek_id=proyek_id,
        pengiriman_id=pengiriman_id,
        jenis_transaksi=jenis_transaksi
    )


def hapus_kas_kantor(kas_kantor_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
    return _keuangan_service.hapus_kas_kantor(kas_kantor_id, mode)


def get_kas_kantor_list(start_date: Optional[str] = None, 
                        end_date: Optional[str] = None, 
                        kategori: Optional[str] = None,
                        jenis_transaksi: Optional[str] = None,
                        search: Optional[str] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_kas_kantor_list(
        start_date=start_date,
        end_date=end_date,
        kategori=kategori,
        jenis_transaksi=jenis_transaksi,
        search=search
    )


def get_biaya_kendaraan_list(kendaraan_id: Optional[int] = None,
                             start_date: Optional[str] = None,
                             end_date: Optional[str] = None,
                             kategori: Optional[str] = None,
                             search: Optional[str] = None,
                             driver: Optional[str] = None,
                             proyek_id: Optional[int] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_biaya_kendaraan_list(
        kendaraan_id=kendaraan_id,
        start_date=start_date,
        end_date=end_date,
        kategori=kategori,
        search=search,
        driver=driver,
        proyek_id=proyek_id
    )


def get_biaya_kendaraan_by_id(biaya_id: int) -> Optional[Dict[str, Any]]:
    return _keuangan_service.get_biaya_kendaraan_by_id(biaya_id)


def get_pengiriman_pending_bbm(kendaraan_id: Optional[int] = None, no_plat: Optional[str] = None) -> List[Dict[str, Any]]:
    return _produksi_service.get_pending_bbm(kendaraan_id, no_plat)


def catat_bbm_solar_pengiriman(pengiriman_id: int, solar_liter: float, 
                               tanggal: Optional[str] = None, 
                               keterangan: Optional[str] = None, 
                               user_id: Optional[int] = None) -> Tuple[bool, str]:
    return _produksi_service.catat_bbm_solar_pengiriman(
        pengiriman_id=pengiriman_id,
        solar_liter=solar_liter,
        tanggal=tanggal,
        keterangan=keterangan,
        user_id=user_id
    )


def set_bbm_tangki_cukup(pengiriman_id: int, user_id: Optional[int] = None) -> Tuple[bool, str]:
    return _produksi_service.set_bbm_tangki_cukup(pengiriman_id, user_id)


def get_biaya_by_pengiriman_id(pengiriman_id: int) -> Optional[Dict[str, Any]]:
    return _produksi_service.get_biaya_by_pengiriman_id(pengiriman_id)


def update_status_bbm_pengiriman(pengiriman_id: int, status_bbm: str, solar_liter: float = 0.0) -> bool:
    return _produksi_service.update_status_bbm_pengiriman(pengiriman_id, status_bbm, solar_liter)

def get_all_drivers() -> List[str]:
    return _keuangan_service.get_all_drivers()


def get_rekap_biaya_per_kendaraan(start_date: Optional[str] = None, 
                                  end_date: Optional[str] = None,
                                  jenis_kendaraan: Optional[str] = None,
                                  search: Optional[str] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_rekap_biaya_per_kendaraan(
        start_date=start_date,
        end_date=end_date,
        jenis_kendaraan=jenis_kendaraan,
        search=search
    )


def get_stat_keuangan_kendaraan() -> Dict[str, Any]:
    return _keuangan_service.get_stat_keuangan_kendaraan()


def get_ringkasan_kas_kantor(start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, float]:
    return _keuangan_service.get_ringkasan_kas_kantor(start_date, end_date)



# ==============================================================================
# PILAR 4: KEUANGAN - GAJI KARYAWAN (PAYROLL PEKERJA)
# ==============================================================================

def catat_gaji_karyawan(tanggal_bayar: str, periode_gaji: str, nama_karyawan: str, 
                        nominal_gaji: float, jabatan: str = "", potongan_tunjangan: float = 0.0, 
                        metode_bayar: str = "Tunai", keterangan: str = "") -> int:
    return _keuangan_service.catat_gaji_karyawan(
        tanggal_bayar=tanggal_bayar,
        periode_gaji=periode_gaji,
        nama_karyawan=nama_karyawan,
        nominal_gaji=nominal_gaji,
        jabatan=jabatan,
        potongan_tunjangan=potongan_tunjangan,
        metode_bayar=metode_bayar,
        keterangan=keterangan
    )


def hapus_gaji_karyawan(gaji_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
    return _keuangan_service.hapus_gaji_karyawan(gaji_id, mode)


def get_gaji_karyawan_list(start_date: Optional[str] = None, end_date: Optional[str] = None, periode: Optional[str] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_gaji_karyawan_list(start_date, end_date, periode)


def get_ringkasan_gaji_karyawan() -> Dict[str, float]:
    return _keuangan_service.get_ringkasan_gaji_karyawan()


# Convenience Aliases
save_kas_kantor = catat_kas_kantor
delete_kas_kantor = hapus_kas_kantor
save_gaji_karyawan = catat_gaji_karyawan
delete_gaji_karyawan = hapus_gaji_karyawan


# ==============================================================================
# BUKU KAS UTAMA & SALDO KAS TERPADU (SINGLE SOURCE OF TRUTH)
# ==============================================================================

def catat_kas_manual(tanggal: str, keterangan: str, masuk: float, keluar: float, kategori: str = "Modal Awal") -> int:
    return _keuangan_service.catat_kas_manual(tanggal, keterangan, masuk, keluar, kategori)


def catat_kas(tanggal: str, keterangan: str, masuk: float, keluar: float, kategori: str = "Operasional") -> int:
    return _keuangan_service.catat_kas(tanggal, keterangan, masuk, keluar, kategori)


def hapus_kas(kas_id: int, mode: str = "kembalikan_saldo") -> Tuple[bool, str]:
    return _keuangan_service.hapus_kas(kas_id, mode)


def get_saldo_kas(start_date: Optional[str] = None, end_date: Optional[str] = None, search: Optional[str] = None, kategori: Optional[str] = None) -> List[Dict[str, Any]]:
    return _keuangan_service.get_saldo_kas(start_date, end_date, search, kategori)


def get_ringkasan_kas(start_date: Optional[str] = None, end_date: Optional[str] = None) -> Dict[str, float]:
    return _keuangan_service.get_ringkasan_kas(start_date, end_date)



# ==============================================================================
# DASHBOARD STATS & REKAP (FACADE DELEGATION)
# ==============================================================================

def get_dashboard_data(user_id: Optional[int] = None) -> Dict[str, Any]:
    return _dashboard_service.get_dashboard_data(user_id)


def get_proyek_volume_distribution(filter_time: str = "semua") -> Dict[str, Any]:
    return _dashboard_service.get_proyek_volume_distribution(filter_time)


# ==============================================================================
# PENGATURAN & BACKUP (FACADE DELEGATION)
# ==============================================================================

def get_settings() -> Dict[str, str]:
    return _setting_service.get_settings()


def save_setting(kunci: str, nilai: str):
    _setting_service.save_setting(kunci, nilai)


def get_default_backup_dir() -> str:
    return _setting_service.get_default_backup_dir()


def backup_db(destination_filepath: str) -> Tuple[bool, str]:
    return _setting_service.backup_db(destination_filepath)


def restore_db(source_filepath: str) -> Tuple[bool, str]:
    return _setting_service.restore_db(source_filepath)


def reset_data_operasional() -> Tuple[bool, str]:
    return _setting_service.reset_data_operasional()


def reset_data_transaksi() -> Tuple[bool, str]:
    return _setting_service.reset_data_transaksi()


def reset_database_factory() -> Tuple[bool, str]:
    return _setting_service.reset_database_factory(
        seed_default_fn=seed_default_data,
        sync_kode_beton_fn=sinkronkan_kode_beton_standar
    )



# ==============================================================================
# DEMO DATA SEEDER LENGKAP & TERINTEGRASI
# ==============================================================================

def seed_data_ringkas() -> Tuple[bool, str]:
    """
    Mengisi database dengan data contoh transaksi ringkas (sedikit saja, realistis & terintegrasi):
    - 1 entri Modal Awal Kas (Rp 50.000.000)
    - 6 penerimaan stok material awal (Semen 10 ton, Pasir 15 ton, Split 20 ton, Air 10.000 L, Solar 1.000 L, Admixture 200 L)
    - 1 transaksi pembayaran cicilan semen ke supplier (Rp 5.000.000)
    - 3 transaksi pengiriman cor beton (SJ) untuk 3 proyek berbeda
    - 1 transaksi penerimaan pembayaran termin dari proyek klien (Rp 3.000.000)
    - 1 transaksi pengeluaran operasional kas kantor untuk BBM (Rp 1.500.000)
    - 1 transaksi pembayaran gaji supir mixer (Rp 2.200.000)
    """
    try:
        init_db()
        with get_connection() as conn:
            # 1. Bersihkan transaksi lama secara aman FK
            _clear_all_transactions(conn)
            cursor = conn.cursor()

            # 2. Master Proyek
            proyeks = [
                ("Proyek Pelebaran Windusari", "Kec. Windusari, Magelang", "aktif", "Pekerjaan jalan & saluran Windusari"),
                ("Proyek Pelebaran Jembatan", "Jembatan Kali Progo", "aktif", "Pekerjaan pelebaran jembatan utama"),
                ("Proyek Pelebaran Puring", "Puring, Magelang", "aktif", "Pelebaran jalan area Puring"),
                ("Proyek Pelebaran Polres", "Area Kantor Polres", "aktif", "Pembangunan & pengecoran area Polres")
            ]
            proyek_map = {}
            for nama, lok, stat, ket in proyeks:
                cursor.execute("SELECT id FROM proyek WHERE nama = ?", (nama,))
                row = cursor.fetchone()
                if row:
                    p_id = row["id"]
                    cursor.execute("UPDATE proyek SET lokasi=?, status=?, keterangan=? WHERE id=?", (lok, stat, ket, p_id))
                else:
                    cursor.execute("INSERT INTO proyek (nama, lokasi, status, keterangan) VALUES (?, ?, ?, ?)", (nama, lok, stat, ket))
                    p_id = cursor.lastrowid
                proyek_map[nama] = p_id

            # Ambil ID material & harga beli terkini yang sudah diset user (jika ada)
            cursor.execute("SELECT id, LOWER(nama) AS nama_lower, kode, harga_beli_terbaru FROM material")
            mat_rows = cursor.fetchall()
            mat_map = {r["nama_lower"]: r["id"] for r in mat_rows}
            mat_price_map = {r["nama_lower"]: (float(r["harga_beli_terbaru"]) if (r["harga_beli_terbaru"] and float(r["harga_beli_terbaru"]) > 0) else None) for r in mat_rows}

            cursor.execute("SELECT id, kode, harga_jual_per_m3, biaya_operasional_per_m3 FROM mutu_beton")
            mutu_map = {r["kode"]: dict(r) for r in cursor.fetchall()}

            # 3. Modal Awal Kas (Rp 50.000.000)
            cursor.execute("""
            INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id)
            VALUES ('2026-09-08', 'Modal Awal Kas Operasional Batching Plant', 50000000.0, 0, 50000000.0, 'Modal Awal', 'manual', NULL)
            """)

            # 4. Stok Masuk Material (Sedikit saja - gunakan harga master terkini user)
            stok_masuk_data = [
                # Semen (kg) - 10.000 kg (10 ton)
                (mat_map.get("semen"), "2026-09-08", 10000.0, "H 9102 OA", "PT Semen Indonesia (Gresik)", mat_price_map.get("semen") or 1150.0, "Semen Curah OPC Type 1 (10 Ton)"),
                # Pasir (kg) - 15.000 kg
                (mat_map.get("pasir"), "2026-09-08", 15000.0, "AA 8111 FA", "CV Pasir Merapi Muntilan", mat_price_map.get("pasir") or 150.0, "Pasir Pasang Merapi Grade A"),
                # Split 1.2 (kg) - 20.000 kg
                (mat_map.get("split 1.2"), "2026-09-08", 20000.0, "AA 8201 GA", "Stone Crusher Clereng", mat_price_map.get("split 1.2") or 160.0, "Batu Pecah / Split 1-2 Standar Cor"),
                # Air (Liter) - 10.000 liter
                (mat_map.get("air"), "2026-09-08", 10000.0, "-", "Sumur Artesis Plant", mat_price_map.get("air") or 10.0, "Air Bersih Tandon Utama"),
                # Solar (Liter) - 1.000 liter
                (mat_map.get("solar"), "2026-09-08", 1000.0, "-", "SPBU Pertamina Secang", mat_price_map.get("solar") or 14500.0, "Bahan Bakar Genset & Wheel Loader"),
                # Admixture (Liter) - 200 liter
                (mat_map.get("admixture"), "2026-09-08", 200.0, "B 9901 SIK", "PT Sika Indonesia", mat_price_map.get("admixture") or 22000.0, "Sikament NN High Range Water Reducer")
            ]

            semen_id = None
            for m_id, tgl, jml, plat, supp, hrg, ket in stok_masuk_data:
                if not m_id:
                    continue
                tot = jml * hrg
                
                cursor.execute("SELECT kode FROM material WHERE id = ?", (m_id,))
                m_kd = cursor.fetchone()["kode"]
                is_smn = (m_kd == "MAT-SMN")
                current_semen_id = None
                
                if is_smn:
                    ton = jml / 1000.0
                    hrg_ton = hrg * 1000.0
                    no_do = f"DO-SMN-{tgl.replace('-', '')}-{int(ton)}T"
                    cursor.execute("""
                    INSERT INTO pembayaran_semen (no_order, supplier, tanggal_order, tanggal_datang, jumlah_ton, harga_per_ton, total_harga, keterangan)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """, (no_do, supp, tgl, tgl, ton, hrg_ton, tot, ket))
                    current_semen_id = cursor.lastrowid
                    semen_id = current_semen_id

                cursor.execute("""
                INSERT INTO stok_masuk (material_id, tanggal, jumlah, no_plat, supplier, harga_satuan, total_biaya, pembayaran_semen_id, keterangan)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (m_id, tgl, jml, plat, supp, hrg, tot, current_semen_id, ket))
                stk_in_id = cursor.lastrowid
                
                if current_semen_id:
                    cursor.execute("UPDATE pembayaran_semen SET stok_masuk_id = ? WHERE id = ?", (stk_in_id, current_semen_id))

                cursor.execute("""
                UPDATE material SET stok_saat_ini = stok_saat_ini + ?, harga_beli_terbaru = ? WHERE id = ?
                """, (jml, hrg, m_id))

                cursor.execute("""
                INSERT INTO material_harga_histori (material_id, tanggal, harga_beli, keterangan)
                VALUES (?, ?, ?, ?)
                """, (m_id, tgl, hrg, f"Penerimaan {supp}"))

            # 5. Pembayaran Cicilan Semen (1 transaksi: Rp 5.000.000)
            if semen_id:
                cursor.execute("""
                INSERT INTO pembayaran_semen_cicilan (pembayaran_semen_id, tanggal, nominal, metode, keterangan)
                VALUES (?, '2026-09-10', 5000000.0, 'Transfer Mandiri', 'Pembayaran Termin 1 Semen Curah 10 Ton')
                """, (semen_id,))

            # 6. Pengiriman Beton (Hanya 3 Transaksi Ringkas)
            pengiriman_data = [
                ("2026-09-10", "SJ-20260910-001", "K-250", 5.0, "Proyek Pelebaran Windusari", "STA 0+200 - 0+250", "AA 8123 AB", "Supriyanto", "Pengecoran rigid pavement, slump 12±2 cm"),
                ("2026-09-11", "SJ-20260911-001", "K-300", 6.0, "Proyek Pelebaran Jembatan", "Abutment Jembatan Sisi Barat", "AA 8456 CB", "Slamet Riyadi", "Mutu K-300 struktur abutment"),
                ("2026-09-12", "SJ-20260912-001", "K-225", 4.0, "Proyek Pelebaran Puring", "Plat Saluran Drainase", "AA 8990 BB", "Joko Susilo", "Cor plat lantai saluran drainase")
            ]

            for tgl, no_sj, k_mutu, vol, nm_pr, tujuan, plat, driver, cat in pengiriman_data:
                m_data = mutu_map.get(k_mutu)
                pr_id = proyek_map.get(nm_pr)
                if not m_data or not pr_id:
                    continue
                
                m_id = m_data["id"]
                h_jual = float(m_data["harga_jual_per_m3"]) if m_data.get("harga_jual_per_m3") is not None else 850000.0
                b_ops = float(m_data["biaya_operasional_per_m3"]) if m_data.get("biaya_operasional_per_m3") is not None else 0.0

                # Hitung HPP
                calc_hpp = calculate_mutu_hpp_from_cursor(cursor, m_id, b_ops)
                hpp_m3 = calc_hpp["hpp_per_m3"]
                tot_hpp = hpp_m3 * vol
                tot_pendapatan = h_jual * vol
                laba_rp = tot_pendapatan - tot_hpp
                laba_pct = (laba_rp / tot_pendapatan * 100.0) if tot_pendapatan > 0 else 0.0

                cursor.execute("""
                INSERT INTO pengiriman (
                    no_surat_jalan, tanggal, mutu_beton_id, volume_m3, proyek_id, tujuan_pengiriman, 
                    no_plat_truk, driver, hpp_per_m3, total_hpp, harga_jual_per_m3, total_pendapatan, 
                    margin_laba_rp, margin_laba_persen, catatan
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (no_sj, tgl, m_id, vol, pr_id, tujuan, plat, driver, hpp_m3, tot_hpp, h_jual, tot_pendapatan, laba_rp, laba_pct, cat))
                p_id = cursor.lastrowid
                
                # Potong stok material
                cursor.execute("SELECT material_id, jumlah_per_m3 FROM mutu_beton_resep WHERE mutu_beton_id = ?", (m_id,))
                for r in cursor.fetchall():
                    mat_pakai = r["jumlah_per_m3"] * vol
                    cursor.execute("""
                    INSERT INTO pengiriman_detail (pengiriman_id, material_id, jumlah_terpakai)
                    VALUES (?, ?, ?)
                    """, (p_id, r["material_id"], mat_pakai))
                    cursor.execute("""
                    UPDATE material SET stok_saat_ini = stok_saat_ini - ? WHERE id = ?
                    """, (mat_pakai, r["material_id"]))

                # Catat piutang proyek
                cursor.execute("""
                INSERT INTO proyek_piutang (
                    proyek_id, pengiriman_id, tanggal, no_surat_jalan, mutu_beton_kode, volume_m3, 
                    harga_satuan_m3, total_tagihan, keterangan
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (pr_id, p_id, tgl, no_sj, k_mutu, vol, h_jual, tot_pendapatan, f"Pengecoran {k_mutu} ({vol} m³) - {tujuan}"))

            # 7. Penerimaan Pembayaran Termin Masuk (1 Transaksi: Rp 3.000.000)
            cursor.execute("""
            INSERT INTO proyek_pembayaran (proyek_id, tanggal, nominal, metode, nomor_bukti, keterangan)
            VALUES (?, '2026-09-12', 3000000.0, 'Transfer BCA', 'TRF-BCA-5512', 'Penerimaan Termin 1 Cor Rigid Jalan Windusari')
            """, (proyek_map["Proyek Pelebaran Windusari"],))

            # 8. Pengeluaran Kas Kantor (1 Transaksi: Rp 1.500.000)
            cursor.execute("""
            INSERT INTO kas_kantor (tanggal, nomor_nota, kategori, nominal, penerima_toko, keterangan, lampiran_foto)
            VALUES ('2026-09-11', 'NOTA-01/BBM', 'BBM / Solar Operasional', 1500000.0, 'SPBU 44.561.01 Secang', 'BBM Solar Truk Mixer untuk Pengiriman Windusari & Jembatan', '')
            """)

            # 9. Gaji Karyawan (1 Transaksi: Rp 2.200.000)
            cursor.execute("""
            INSERT INTO gaji_karyawan (tanggal_bayar, periode_gaji, nama_karyawan, jabatan, nominal_gaji, potongan_tunjangan, total_dibayar, metode_bayar, keterangan)
            VALUES ('2026-09-12', 'Minggu 2 Sept 2026', 'Supriyanto', 'Supir Truk Mixer', 2000000.0, 200000.0, 2200000.0, 'Tunai', 'Gaji Mingguan + Uang Ritase Truk AA 8123 AB')
            """)

            # 10. Hitung Ulang Arus Kas Master Terpadu
            recalculate_master_kas_balances(cursor)

            conn.commit()

        return True, "Data contoh ringkas (sedikit saja & terpadu) berhasil dimuat!"
    except Exception as e:
        return False, f"Gagal memuat data contoh ringkas: {str(e)}"


def seed_demo_data() -> Tuple[bool, str]:
    """Mengisi database dengan data contoh transaksi lengkap, realistis, dan terintegrasi 4 pilar"""
    try:
        init_db()
        with get_connection() as conn:
            # 1. Bersihkan transaksi lama secara aman FK & hapus master proyek/kendaraan/material kotor
            _clear_all_transactions(conn)
            cursor = conn.cursor()
            cursor.execute("DELETE FROM proyek")
            cursor.execute("DELETE FROM kendaraan")
            cursor.execute("DELETE FROM material WHERE kode NOT IN ('MAT-SMN', 'MAT-PSR', 'MAT-SP12', 'MAT-SP11', 'MAT-ABU', 'MAT-AIR', 'MAT-ADMIX', 'MAT-SLR')")
            
            # 2. Master Proyek (Luar & Dalam, Aktif & Selesai)
            proyeks = [
                ("Proyek Pelebaran Jalan Windusari", "Kec. Windusari, Magelang", "aktif", "luar", "Pekerjaan rigid pavement & pelebaran jalan"),
                ("Proyek Pembangunan Jembatan Kali Progo", "Secang - Temanggung", "aktif", "luar", "Konstruksi abutment & pier jembatan"),
                ("Proyek Gedung Rawat Inap RSUD", "Muntilan, Magelang", "aktif", "luar", "Struktur balok, kolom, & plat lantai"),
                ("Proyek Rigid Pavement Lingkar Selatan", "Magelang Selatan", "aktif", "luar", "Pengecoran jalan beton kelas 1"),
                ("Proyek Perumahan Griya Asri Harmoni", "Mertoyudan, Magelang", "aktif", "dalam", "Jalan lingkungan & drainase internal PT"),
                ("Proyek Drainase & Box Culvert Poros Timur", "Grabag, Magelang", "selesai", "luar", "Pemasangan box culvert & saluran irigasi")
            ]
            proyek_map = {}
            for nama, lok, stat, tipe, ket in proyeks:
                cursor.execute("INSERT INTO proyek (nama, lokasi, status, tipe_proyek, keterangan) VALUES (?, ?, ?, ?, ?)", (nama, lok, stat, tipe, ket))
                proyek_map[nama] = cursor.lastrowid

            # 3. Master Armada Kendaraan
            kendaraans = [
                ("AA 8456 CB", "Truk Mixer TM-01", "Truk Mixer", 7.0, "Slamet Riyadi", "operasional", "Sedang bertugas pengiriman ke Proyek Jembatan Kali Progo", "Kapasitas 7 m³ Hino 500"),
                ("AA 8990 BB", "Truk Mixer TM-02", "Truk Mixer", 7.0, "Joko Susilo", "tersedia", "Standby di Batching Plant", "Kapasitas 7 m³ Isuzu Giga"),
                ("AA 8123 AB", "Truk Mixer TM-03", "Truk Mixer", 7.0, "Supriyanto", "operasional", "Sedang bertugas pengiriman ke Proyek Pelebaran Jalan Windusari", "Kapasitas 7 m³ Hino 500"),
                ("AA 8234 XY", "Truk Mixer TM-04", "Truk Mixer", 7.0, "Budi Santoso", "servis", "Perbaikan hidrolik corong mixer di bengkel", "Kapasitas 7 m³ Mitsubishi Fuso"),
                ("AA 9012 CB", "Wheel Loader L-01", "Wheel Loader", 1.8, "Bambang Kurniawan", "tersedia", "Standby muat agregat pasir & split", "Alat muat batching plant"),
                ("AA 8555 FA", "Dump Truck DT-01", "Dump Truck", 10.0, "Agus Prasetyo", "tersedia", "Standby pengangkutan material", "Dump truck 10 ton pengangkut pasir")
            ]
            kendaraan_map = {}
            for plat, nama_k, jns, kap, drv, stat_k, ket_k, cat_k in kendaraans:
                cursor.execute("SELECT id FROM kendaraan WHERE no_plat = ?", (plat,))
                row_k = cursor.fetchone()
                if row_k:
                    k_id = row_k["id"]
                    cursor.execute("UPDATE kendaraan SET nama_kendaraan=?, jenis_kendaraan=?, kapasitas_m3=?, driver_default=?, status=?, keterangan_operasional=?, catatan=? WHERE id=?", 
                                   (nama_k, jns, kap, drv, stat_k, ket_k, cat_k, k_id))
                else:
                    cursor.execute("INSERT INTO kendaraan (no_plat, nama_kendaraan, jenis_kendaraan, kapasitas_m3, driver_default, status, keterangan_operasional, catatan) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                   (plat, nama_k, jns, kap, drv, stat_k, ket_k, cat_k))
                    k_id = cursor.lastrowid
                kendaraan_map[plat] = k_id

            # Ambil ID material & mutu beton
            cursor.execute("SELECT id, LOWER(nama) AS nama_lower, kode, harga_beli_terbaru FROM material")
            mat_map = {r["nama_lower"]: r["id"] for r in cursor.fetchall()}
            
            cursor.execute("SELECT id, kode, harga_jual_per_m3, biaya_operasional_per_m3 FROM mutu_beton")
            mutu_map = {r["kode"]: dict(r) for r in cursor.fetchall()}

            # 4. Modal Awal Kas Plant
            cursor.execute("""
            INSERT INTO saldo_kas (tanggal, keterangan, saldo_masuk, saldo_keluar, total_saldo, kategori, referensi_tipe, referensi_id)
            VALUES ('2026-08-28', 'Modal Awal Kas Operasional Batching Plant AKP', 100000000.0, 0, 100000000.0, 'Modal Awal', 'manual', NULL)
            """)

            # 5. Stok Masuk Material (Lengkap dengan Semen, Agregat, Admixture & Solar)
            stok_masuk_data = [
                # Semen (kg) - Rp 1.150/kg
                (mat_map.get("semen"), "2026-08-28", "2026-08-28", 30000.0, "H 9102 OA", "PT Semen Indonesia (Gresik)", 1150.0, "kantor", "2026-09-11", "Semen Curah OPC Type 1 (Tronton 30 Ton)"),
                (mat_map.get("semen"), "2026-09-02", "2026-09-02", 30000.0, "AB 8912 CD", "PT Semen Indonesia (Gresik)", 1150.0, "kantor", "2026-09-16", "Semen Curah OPC Type 1 (Tronton 30 Ton)"),
                (mat_map.get("semen"), "2026-09-05", "2026-09-05", 30000.0, "H 9102 OA", "PT Semen Indonesia (Gresik)", 1150.0, "kantor", "2026-09-25", "Semen Curah OPC Type 1 (Tronton 30 Ton)"),
                # Pasir (kg) - Rp 150/kg
                (mat_map.get("pasir"), "2026-08-28", "2026-08-28", 50000.0, "AA 8111 FA", "CV Pasir Merapi Muntilan", 150.0, "kantor", "2026-09-11", "Pasir Pasang Merapi Grade A"),
                (mat_map.get("pasir"), "2026-09-01", "2026-09-01", 60000.0, "AA 8112 FA", "CV Pasir Merapi Muntilan", 150.0, "kantor", "2026-09-15", "Pasir Pasang Merapi Grade A"),
                (mat_map.get("pasir"), "2026-09-04", "2026-09-04", 60000.0, "AA 8113 FA", "CV Pasir Merapi Muntilan", 150.0, "kantor", "2026-09-18", "Pasir Pasang Merapi Grade A"),
                # Split 1.2 (kg) - Rp 160/kg
                (mat_map.get("split 1.2"), "2026-08-28", "2026-08-28", 60000.0, "AA 8201 GA", "Stone Crusher Clereng", 160.0, "kantor", "2026-09-11", "Batu Pecah / Split 1-2 Standar Cor"),
                (mat_map.get("split 1.2"), "2026-09-01", "2026-09-01", 70000.0, "AA 8202 GA", "Stone Crusher Clereng", 160.0, "kantor", "2026-09-15", "Batu Pecah / Split 1-2 Standar Cor"),
                (mat_map.get("split 1.2"), "2026-09-04", "2026-09-04", 70000.0, "AA 8203 GA", "Stone Crusher Clereng", 160.0, "kantor", "2026-09-18", "Batu Pecah / Split 1-2 Standar Cor"),
                # Split 1.1 (kg) - Rp 170/kg
                (mat_map.get("split 1.1"), "2026-08-29", "2026-08-29", 30000.0, "AA 8205 GA", "Stone Crusher Clereng", 170.0, "kantor", "2026-09-12", "Batu Pecah / Split 1-1 Screening"),
                (mat_map.get("split 1.1"), "2026-09-03", "2026-09-03", 30000.0, "AA 8206 GA", "Stone Crusher Clereng", 170.0, "kantor", "2026-09-17", "Batu Pecah / Split 1-1 Screening"),
                # Abu Batu (kg) - Rp 140/kg
                (mat_map.get("abu batu"), "2026-08-29", "2026-08-29", 25000.0, "AA 8207 GA", "Stone Crusher Clereng", 140.0, "kantor", "2026-09-12", "Abu Batu Halus Pengisi"),
                # Air (Liter) - Rp 10/liter
                (mat_map.get("air"), "2026-08-28", "2026-08-28", 60000.0, "-", "Sumur Artesis Plant", 10.0, "kantor", "2026-09-11", "Air Bersih Tandon Utama"),
                (mat_map.get("air"), "2026-09-03", "2026-09-03", 60000.0, "-", "Sumur Artesis Plant", 10.0, "kantor", "2026-09-17", "Air Bersih Tandon Utama"),
                # Admixture (Liter) - Rp 22.000/liter
                (mat_map.get("admixture"), "2026-08-28", "2026-08-28", 1500.0, "B 9901 SIK", "PT Sika Indonesia", 22000.0, "kantor", "2026-09-20", "Sikament NN High Range Water Reducer"),
                (mat_map.get("admixture"), "2026-09-04", "2026-09-04", 1000.0, "B 9901 SIK", "PT Sika Indonesia", 22000.0, "kantor", "2026-09-28", "Sikament NN High Range Water Reducer"),
                # Solar (Liter) - Rp 14.500/liter
                (mat_map.get("solar"), "2026-08-28", "2026-08-28", 2000.0, "B 9411 PER", "PT Pertamina Patra Niaga", 14500.0, "kantor", "2026-09-11", "Solar Industri B35 Pengisian Tangki Induk PT"),
                (mat_map.get("solar"), "2026-09-03", "2026-09-03", 2000.0, "B 9412 PER", "PT Pertamina Patra Niaga", 14500.0, "perusahaan", "2026-09-25", "Solar Industri B35 Stok Cadangan PT")
            ]

            semen_order_ids = []
            for m_id, tgl_ord, tgl_dtg, jml, plat, supp, hrg, kat_piutang, jt, ket in stok_masuk_data:
                if not m_id:
                    continue
                tot = jml * hrg
                
                cursor.execute("SELECT kode, nama FROM material WHERE id = ?", (m_id,))
                m_row = cursor.fetchone()
                m_kd = m_row["kode"]
                m_nm = m_row["nama"]
                is_smn = (m_kd == "MAT-SMN" or "semen" in m_nm.lower() or m_kd == "MAT-SOLAR" or "solar" in m_nm.lower())
                semen_id = None
                
                if is_smn:
                    ton = jml / 1000.0 if "semen" in m_nm.lower() else jml
                    hrg_ton = hrg * 1000.0 if "semen" in m_nm.lower() else hrg
                    prefix = "DO-SMN" if "semen" in m_nm.lower() else "DO-SOLAR"
                    unit_str = f"{int(ton)}T" if "semen" in m_nm.lower() else f"{int(jml)}L"
                    no_do = f"{prefix}-{tgl_ord.replace('-', '')}-{unit_str}"
                    cursor.execute("""
                    INSERT INTO pembayaran_semen (no_order, supplier, tanggal_order, tanggal_datang, jumlah_ton, harga_per_ton, total_harga, kategori_piutang, material_id, jatuh_tempo, keterangan)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (no_do, supp, tgl_ord, tgl_dtg, ton, hrg_ton, tot, kat_piutang, m_id, jt, ket))
                    semen_id = cursor.lastrowid
                    semen_order_ids.append((semen_id, prefix, tot))

                cursor.execute("""
                INSERT INTO stok_masuk (material_id, tanggal, tanggal_datang, jumlah, no_plat, supplier, harga_satuan, total_biaya, kategori_piutang, jatuh_tempo, pembayaran_semen_id, keterangan)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (m_id, tgl_ord, tgl_dtg, jml, plat, supp, hrg, tot, kat_piutang, jt, semen_id, ket))
                stk_in_id = cursor.lastrowid
                
                if semen_id:
                    cursor.execute("UPDATE pembayaran_semen SET stok_masuk_id = ? WHERE id = ?", (stk_in_id, semen_id))

                cursor.execute("""
                UPDATE material SET stok_saat_ini = stok_saat_ini + ?, harga_beli_terbaru = ? WHERE id = ?
                """, (jml, hrg, m_id))

                cursor.execute("""
                INSERT INTO material_harga_histori (material_id, tanggal, harga_beli, keterangan)
                VALUES (?, ?, ?, ?)
                """, (m_id, tgl_ord, hrg, f"Penerimaan {supp}"))

            # 6. Pembayaran Cicilan Hutang Semen & Material
            if len(semen_order_ids) >= 1:
                cursor.execute("""
                INSERT INTO pembayaran_semen_cicilan (pembayaran_semen_id, tanggal, nominal, metode, keterangan)
                VALUES (?, '2026-08-30', 34500000.0, 'Transfer Mandiri', 'Pelunasan Order Semen Curah 30 Ton (DO-SMN Pertama)')
                """, (semen_order_ids[0][0],))
            if len(semen_order_ids) >= 2:
                cursor.execute("""
                INSERT INTO pembayaran_semen_cicilan (pembayaran_semen_id, tanggal, nominal, metode, keterangan)
                VALUES (?, '2026-09-04', 20000000.0, 'Transfer Mandiri', 'Pembayaran Termin 1 Semen Curah 30 Ton (DO-SMN Kedua)')
                """, (semen_order_ids[1][0],))
            
            for sid, pfx, tot_v in semen_order_ids:
                if pfx == "DO-SOLAR" and tot_v == 29000000.0:
                    cursor.execute("""
                    INSERT INTO pembayaran_semen_cicilan (pembayaran_semen_id, tanggal, nominal, metode, keterangan)
                    VALUES (?, '2026-08-31', 29000000.0, 'Transfer Mandiri', 'Pelunasan Pembelian Solar Tangki Induk 2.000 L')
                    """, (sid,))
                    break

            # 7. Pembuangan Material (Waste / Kerusakan / Afkir)
            pembuangan_data = [
                (mat_map.get("semen"), "2026-08-31", 200.0, "kg", "Kantong semen sobek & mengeras terkena hujan deras", "Agus Wahyudi", 1),
                (mat_map.get("pasir"), "2026-09-02", 500.0, "kg", "Tercampur lempung basah saat pemuatan dump truck", "Bambang Kurniawan", 1),
                (mat_map.get("admixture"), "2026-09-04", 15.0, "liter", "Tumpahan kaleng drum saat pemindahan ke batching mixer", "Slamet Riyadi", 1)
            ]
            for m_id, tgl_b, jml_b, sat_b, als_b, pet_b, u_id in pembuangan_data:
                if m_id:
                    cursor.execute("""
                    INSERT INTO material_pembuangan (material_id, tanggal, jumlah, satuan, alasan, petugas, user_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """, (m_id, tgl_b, jml_b, sat_b, als_b, pet_b, u_id))
                    cursor.execute("UPDATE material SET stok_saat_ini = MAX(0, stok_saat_ini - ?) WHERE id = ?", (jml_b, m_id))

            # 8. Transaksi Pengiriman / Produksi Dispatch & Piutang Proyek Otomatis
            pengiriman_data = [
                # 1 Sept 2026
                ("2026-09-01", "SJ-20260901-001", "K-250", 6.0, "Proyek Pelebaran Jalan Windusari", "STA 0+200 - 0+250", "AA 8123 AB", "Supriyanto", "Terisi", 35.0, "Slump 12±2 cm, cor lancar jalur kiri"),
                ("2026-09-01", "SJ-20260901-002", "K-250", 6.0, "Proyek Pelebaran Jalan Windusari", "STA 0+250 - 0+300", "AA 8456 CB", "Slamet Riyadi", "Terisi", 35.0, "Slump 12±2 cm, agregat merata"),
                ("2026-09-01", "SJ-20260901-003", "K-350", 6.0, "Proyek Pembangunan Jembatan Kali Progo", "Abutment Sisi Barat", "AA 8990 BB", "Joko Susilo", "Terisi", 40.0, "Mutu K-350 struktur abutment"),
                ("2026-09-01", "SJ-20260901-004", "K-300", 6.0, "Proyek Gedung Rawat Inap RSUD", "Kolom Utama Lt 1", "AA 8234 XY", "Budi Santoso", "Tangki Cukup", 0.0, "Slump 10±2 cm pompa beton"),
                
                # 2 Sept 2026
                ("2026-09-02", "SJ-20260902-001", "K-350", 6.0, "Proyek Pembangunan Jembatan Kali Progo", "Abutment Sisi Barat", "AA 8123 AB", "Supriyanto", "Terisi", 40.0, "Slump 10±2 cm, uji silinder 3 sampel"),
                ("2026-09-02", "SJ-20260902-002", "K-300", 6.0, "Proyek Gedung Rawat Inap RSUD", "Balok & Kolom Lt 2", "AA 8456 CB", "Slamet Riyadi", "Terisi", 35.0, "Cor lantai 2 zona barat"),
                ("2026-09-02", "SJ-20260902-003", "K-300", 6.0, "Proyek Gedung Rawat Inap RSUD", "Plat Lantai 2 Zona A", "AA 8234 XY", "Budi Santoso", "Tangki Cukup", 0.0, "Slump 12±2 cm finish trowel"),
                ("2026-09-02", "SJ-20260902-004", "K-250", 6.0, "Proyek Pelebaran Jalan Windusari", "STA 0+300 - 0+350", "AA 8990 BB", "Joko Susilo", "Terisi", 35.0, "Pengecoran rigid pavement"),

                # 3 Sept 2026
                ("2026-09-03", "SJ-20260903-001", "K-300", 6.5, "Proyek Rigid Pavement Lingkar Selatan", "Lajur Lambat STA 2+100", "AA 8123 AB", "Supriyanto", "Terisi", 40.0, "Rigid Pavement Tebal 25cm"),
                ("2026-09-03", "SJ-20260903-002", "K-300", 6.5, "Proyek Rigid Pavement Lingkar Selatan", "Lajur Lambat STA 2+150", "AA 8990 BB", "Joko Susilo", "Terisi", 40.0, "Rigid Pavement Tebal 25cm"),
                ("2026-09-03", "SJ-20260903-003", "K-350", 6.0, "Proyek Pembangunan Jembatan Kali Progo", "Pier Jembatan P1", "AA 8456 CB", "Slamet Riyadi", "Terisi", 40.0, "Pengecoran pilar jembatan"),
                ("2026-09-03", "SJ-20260903-004", "K-300", 6.0, "Proyek Gedung Rawat Inap RSUD", "Plat Lantai 2 Zona B", "AA 8234 XY", "Budi Santoso", "Tangki Cukup", 0.0, "Pengecoran lanjutan plat"),

                # 4 Sept 2026
                ("2026-09-04", "SJ-20260904-001", "K-175", 6.0, "Proyek Perumahan Griya Asri Harmoni", "Jalan Blok C", "AA 8456 CB", "Slamet Riyadi", "Terisi", 30.0, "Pengecoran jalan perumahan internal"),
                ("2026-09-04", "SJ-20260904-002", "K-175", 6.0, "Proyek Perumahan Griya Asri Harmoni", "Saluran Lingkungan", "AA 8990 BB", "Joko Susilo", "Terisi", 30.0, "Pengecoran tutup saluran & drainase internal"),
                ("2026-09-04", "SJ-20260904-003", "K-300", 6.5, "Proyek Rigid Pavement Lingkar Selatan", "Lajur Lambat STA 2+200", "AA 8123 AB", "Supriyanto", "Terisi", 40.0, "Slump 10±2 cm rigid lajur kanan"),
                ("2026-09-04", "SJ-20260904-004", "K-250", 6.0, "Proyek Pelebaran Jalan Windusari", "STA 0+350 - 0+400", "AA 8990 BB", "Joko Susilo", "Terisi", 35.0, "Rigid segmen 4"),

                # 5 Sept 2026
                ("2026-09-05", "SJ-20260905-001", "K-225", 5.0, "Proyek Pelebaran Jalan Windusari", "Bahu Jalan Segmen B", "AA 8123 AB", "Supriyanto", "Terisi", 35.0, "Slump 12±2 cm bahu jalan"),
                ("2026-09-05", "SJ-20260905-002", "K-275", 5.0, "Proyek Drainase & Box Culvert Poros Timur", "Crossing Box Culvert", "AA 8990 BB", "Joko Susilo", "Terisi", 35.0, "Pengecoran top slab box"),
                ("2026-09-05", "SJ-20260905-003", "K-275", 5.0, "Proyek Drainase & Box Culvert Poros Timur", "Wingwall Box Culvert", "AA 8456 CB", "Slamet Riyadi", "Terisi", 35.0, "Pengecoran dinding sayap culvert"),
                ("2026-09-05", "SJ-20260905-004", "K-300", 6.5, "Proyek Rigid Pavement Lingkar Selatan", "Lajur Lambat STA 2+250", "AA 8123 AB", "Supriyanto", "Belum Diisi", 0.0, "Rigid Pavement STA akhir (BBM belum diinput)"),

                # 6 Sept 2026
                ("2026-09-06", "SJ-20260906-001", "K-250", 6.0, "Proyek Pelebaran Jalan Windusari", "STA 0+400 - 0+450", "AA 8123 AB", "Supriyanto", "Terisi", 35.0, "Pengecoran pagi hari jalur kanan"),
                ("2026-09-06", "SJ-20260906-002", "K-350", 6.0, "Proyek Pembangunan Jembatan Kali Progo", "Pier Jembatan P1 Cap", "AA 8456 CB", "Slamet Riyadi", "Belum Diisi", 0.0, "Slump 12±2 cm pier head (BBM belum diinput)")
            ]

            solar_mat_id = mat_map.get("solar")
            for tgl, no_sj, k_mutu, vol, nm_pr, tujuan, plat, driver, st_bbm, bbm_lit, cat in pengiriman_data:
                m_data = mutu_map.get(k_mutu)
                pr_id = proyek_map.get(nm_pr)
                kd_id = kendaraan_map.get(plat)
                if not m_data or not pr_id:
                    continue
                
                m_id = m_data["id"]
                h_jual = float(m_data["harga_jual_per_m3"]) if m_data.get("harga_jual_per_m3") is not None else 850000.0
                b_ops = float(m_data["biaya_operasional_per_m3"]) if m_data.get("biaya_operasional_per_m3") is not None else 0.0

                # Hitung HPP
                calc_hpp = calculate_mutu_hpp_from_cursor(cursor, m_id, b_ops)
                hpp_m3 = calc_hpp["hpp_per_m3"]
                tot_hpp = hpp_m3 * vol
                tot_pendapatan = h_jual * vol
                laba_rp = tot_pendapatan - tot_hpp
                laba_pct = (laba_rp / tot_pendapatan * 100.0) if tot_pendapatan > 0 else 0.0

                cursor.execute("""
                INSERT INTO pengiriman (
                    no_surat_jalan, tanggal, mutu_beton_id, volume_m3, proyek_id, tujuan_pengiriman, 
                    no_plat_truk, driver, kendaraan_id, status_bbm, solar_liter, hpp_per_m3, total_hpp, 
                    harga_jual_per_m3, total_pendapatan, margin_laba_rp, margin_laba_persen, catatan
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (no_sj, tgl, m_id, vol, pr_id, tujuan, plat, driver, kd_id, st_bbm, bbm_lit, hpp_m3, tot_hpp, h_jual, tot_pendapatan, laba_rp, laba_pct, cat))
                p_id = cursor.lastrowid
                
                # Potong stok material
                cursor.execute("SELECT material_id, jumlah_per_m3 FROM mutu_beton_resep WHERE mutu_beton_id = ?", (m_id,))
                for r in cursor.fetchall():
                    mat_pakai = r["jumlah_per_m3"] * vol
                    cursor.execute("""
                    INSERT INTO pengiriman_detail (pengiriman_id, material_id, jumlah_terpakai)
                    VALUES (?, ?, ?)
                    """, (p_id, r["material_id"], mat_pakai))
                    cursor.execute("""
                    UPDATE material SET stok_saat_ini = stok_saat_ini - ? WHERE id = ?
                    """, (mat_pakai, r["material_id"]))

                # Potong stok solar jika berstatus terisi
                if st_bbm == "Terisi" and bbm_lit > 0 and solar_mat_id:
                    cursor.execute("UPDATE material SET stok_saat_ini = MAX(0, stok_saat_ini - ?) WHERE id = ?", (bbm_lit, solar_mat_id))

                # Otomatis catat piutang proyek
                cursor.execute("""
                INSERT INTO proyek_piutang (
                    proyek_id, pengiriman_id, tanggal, no_surat_jalan, mutu_beton_kode, volume_m3, 
                    harga_satuan_m3, total_tagihan, keterangan
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (pr_id, p_id, tgl, no_sj, k_mutu, vol, h_jual, tot_pendapatan, f"Pengecoran {k_mutu} ({vol} m³) - {tujuan}"))

            # 9. Pembayaran Termin Masuk dari Klien Proyek (Total Rp 86.120.000)
            pembayaran_proyek_data = [
                (proyek_map["Proyek Pelebaran Jalan Windusari"], "2026-09-04", 20000000.0, "Transfer BNI", "TRF-BNI-8921", "Penerimaan Termin 1 (DP & Pengecoran Awal Windusari)"),
                (proyek_map["Proyek Pembangunan Jembatan Kali Progo"], "2026-09-04", 23760000.0, "Transfer Mandiri", "TRF-MDR-4412", "Pelunasan Termin Pengecoran Abutment Jembatan Progo"),
                (proyek_map["Proyek Gedung Rawat Inap RSUD"], "2026-09-05", 15000000.0, "Transfer BCA", "TRF-BCA-1002", "Penerimaan Termin 1 Cor Balok & Plat Lt 2 RSUD"),
                (proyek_map["Proyek Rigid Pavement Lingkar Selatan"], "2026-09-05", 18000000.0, "Transfer Bank Jateng", "TRF-BJT-7721", "Penerimaan Termin 1 Dinas PUPR (Rigid Pavement)"),
                (proyek_map["Proyek Perumahan Griya Asri Harmoni"], "2026-09-06", 9360000.0, "Transfer BCA", "TRF-BCA-5510", "Pelunasan Tagihan Internal PT Griya Asri Harmoni")
            ]
            for p_id, tgl, nom, met, buk, ket in pembayaran_proyek_data:
                cursor.execute("""
                INSERT INTO proyek_pembayaran (proyek_id, tanggal, nominal, metode, nomor_bukti, keterangan)
                VALUES (?, ?, ?, ?, ?, ?)
                """, (p_id, tgl, nom, met, buk, ket))

            # 10. Pengeluaran Kas Kantor Harian (Terhubung ke Armada & Operasional Plant)
            tm04_id = kendaraan_map.get("AA 8234 XY")
            tm01_id = kendaraan_map.get("AA 8456 CB")
            l01_id = kendaraan_map.get("AA 9012 CB")
            kas_kantor_data = [
                ("2026-09-01", "NOTA-01/BBM", "BBM / Solar Operasional", 1500000.0, "SPBU 44.561.01 Secang", "BBM Solar Darurat Tambahan Truk Mixer TM-01 Lapangan", tm01_id, "Slamet Riyadi", "Pengeluaran", ""),
                ("2026-09-02", "NOTA-02/SVC", "Servis & Maintenance", 3200000.0, "Bengkel Hidrolik Abadi", "Perbaikan Seal Hidrolik & Penggantian Filter Corong TM-04", tm04_id, "Budi Santoso", "Pengeluaran", ""),
                ("2026-09-02", "NOTA-03/SVC", "Servis & Maintenance", 1250000.0, "Toko Oli Mandiri", "Penggantian Oli Mesin & Filter Wheel Loader L-01", l01_id, "Bambang Kurniawan", "Pengeluaran", ""),
                ("2026-09-03", "NOTA-04/KNS", "Konsumsi & Dapur", 450000.0, "RM Padang Murah", "Konsumsi Lembur Operator & Kru Pengecoran Lapangan", None, "", "Pengeluaran", ""),
                ("2026-09-04", "NOTA-05/ATK", "ATK & Perlengkapan", 350000.0, "Toko Buku & ATK Jaya", "Cetak Kertas Surat Jalan Cor 3 Ply, Tinta Printer & Map Faktur", None, "", "Pengeluaran", ""),
                ("2026-09-05", "NOTA-06/K3", "Perlengkapan Safety & K3", 850000.0, "Safety Equipmentindo", "Pembelian Helm Proyek, Rompi Reflektor & Sarung Tangan Kru", None, "", "Pengeluaran", ""),
                ("2026-09-06", "NOTA-07/KAS", "Pemasukan Kas Kantor", 5000000.0, "Kasir Plant", "Pemasukan Tambahan Saldo Kas Kecil Kantor dari Bendahara", None, "", "Pemasukan", "")
            ]
            for tgl, nota, kat, nom, toko, ket, k_id, drv, jns_t, foto in kas_kantor_data:
                cursor.execute("""
                INSERT INTO kas_kantor (tanggal, nomor_nota, kategori, nominal, penerima_toko, keterangan, kendaraan_id, driver, jenis_transaksi, lampiran_foto)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (tgl, nota, kat, nom, toko, ket, k_id, drv, jns_t, foto))

            # 11. Pembayaran Gaji Karyawan
            gaji_data = [
                ("2026-09-05", "Minggu 1 Sept 2026", "Supriyanto", "Supir Truk Mixer", 2200000.0, 300000.0, 2500000.0, "Tunai", "Gaji Pokok + Uang Ritase 7 Rit"),
                ("2026-09-05", "Minggu 1 Sept 2026", "Slamet Riyadi", "Supir Truk Mixer", 2200000.0, 300000.0, 2500000.0, "Tunai", "Gaji Pokok + Uang Ritase 7 Rit"),
                ("2026-09-05", "Minggu 1 Sept 2026", "Joko Susilo", "Supir Truk Mixer", 2200000.0, 300000.0, 2500000.0, "Tunai", "Gaji Pokok + Uang Ritase 7 Rit"),
                ("2026-09-05", "Minggu 1 Sept 2026", "Agus Wahyudi", "Operator Batching Plant", 2500000.0, 500000.0, 3000000.0, "Transfer Mandiri", "Gaji Mingguan Operator Utama Plant"),
                ("2026-09-05", "Minggu 1 Sept 2026", "Bambang Kurniawan", "Operator Wheel Loader", 2000000.0, 250000.0, 2250000.0, "Tunai", "Gaji Mingguan Operator Loader")
            ]
            for tgl, per, nm, jab, gj, pot, tot, met, ket in gaji_data:
                cursor.execute("""
                INSERT INTO gaji_karyawan (tanggal_bayar, periode_gaji, nama_karyawan, jabatan, nominal_gaji, potongan_tunjangan, total_dibayar, metode_bayar, keterangan)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (tgl, per, nm, jab, gj, pot, tot, met, ket))

            # 12. Sinkronkan dan Hitung Ulang Arus Kas Master
            recalculate_master_kas_balances(cursor)

            # 13. Profil Perusahaan
            cursor.execute("INSERT OR REPLACE INTO pengaturan (kunci, nilai) VALUES ('nama_perusahaan', 'AKP CONTRUCTION BUILDING')")
            cursor.execute("INSERT OR REPLACE INTO pengaturan (kunci, nilai) VALUES ('alamat_perusahaan', 'Jl. Raya Magelang - Secang KM 7, Jawa Tengah')")
            cursor.execute("INSERT OR REPLACE INTO pengaturan (kunci, nilai) VALUES ('telepon_perusahaan', '0812-3456-7890 / (0293) 362819')")
            cursor.execute("INSERT OR REPLACE INTO pengaturan (kunci, nilai) VALUES ('pj_lapangan', 'Ir. H. Sudirman (Plant Manager)')")

            conn.commit()
        return True, "Data contoh transaksi terintegrasi penuh (POS & Keuangan Proyek) berhasil dimuat lengkap!"
    except Exception as e:
        return False, f"Gagal memuat data contoh: {str(e)}"


# ==============================================================================
# MODUL MANAJEMEN PENGGUNA & AUTENTIKASI (USER LOGIN) (FACADE DELEGATION)
# ==============================================================================

def hash_password(password: str, salt: Optional[str] = None) -> str:
    return _user_service.hash_password(password, salt)


def verify_password(password: str, stored_hash: str) -> bool:
    return _user_service.verify_password(password, stored_hash)


def authenticate_user(username: str, password: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    return _user_service.authenticate_user(username, password)


def get_all_users() -> List[Dict[str, Any]]:
    return _user_service.get_all_users()


def create_user(username: str, password: str, nama_lengkap: str, role: str = "Operator", is_active: int = 1) -> Tuple[bool, str]:
    return _user_service.create_user(username, password, nama_lengkap, role, is_active)


def update_user(user_id: int, nama_lengkap: str, is_active: int, role: str = None) -> Tuple[bool, str]:
    return _user_service.update_user(user_id, nama_lengkap, is_active, role)


def change_user_password(user_id: int, new_password: str) -> Tuple[bool, str]:
    return _user_service.change_user_password(user_id, new_password)


def delete_user(user_id: int) -> Tuple[bool, str]:
    return _user_service.delete_user(user_id)


# ==============================================================================
# PENGATURAN UMUM APLIKASI (FACADE DELEGATION)
# ==============================================================================

def get_pengaturan(kunci: str, default: str = "") -> str:
    return _setting_service.get_pengaturan(kunci, default)


def set_pengaturan(kunci: str, nilai: str):
    _setting_service.set_pengaturan(kunci, nilai)


def get_settings() -> Dict[str, str]:
    return _setting_service.get_settings()


def save_setting(kunci: str, nilai: str):
    _setting_service.save_setting(kunci, nilai)




