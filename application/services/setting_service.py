import os
import sqlite3
from typing import Dict, Any, Optional, Tuple, Callable
from infrastructure.database.connection import get_connection, get_db_path
from infrastructure.database.repositories.setting_repository import SettingRepository


def clear_all_transactions(conn):
    """
    Mengosongkan seluruh tabel transaksi secara aman terhadap foreign key constraints.
    Mematikan sementara PRAGMA foreign_keys dan menghapus child table terlebih dahulu.
    Master data material, mutu beton, resep racikan, dan histori harga beli tetap dijaga permanen.
    """
    conn.execute("PRAGMA foreign_keys = OFF")
    cursor = conn.cursor()
    tables = [
        "kas_kantor",
        "proyek_piutang",
        "proyek_pembayaran",
        "tagihan_proyek",
        "gaji_karyawan",
        "saldo_kas",
        "pengiriman_detail",
        "pengiriman",
        "pembayaran_semen_cicilan",
        "pembayaran_semen",
        "stok_masuk",
        "user_stok_log",
        "material_pembuangan"
    ]
    for tbl in tables:
        cursor.execute(f"DELETE FROM {tbl}")

    cursor.execute("UPDATE material SET stok_saat_ini = 0")
    cursor.execute("UPDATE user_material_stok SET stok_saat_ini = 0")
    cursor.execute("DELETE FROM user_stok_log")
    cursor.execute("UPDATE kendaraan SET status = 'tersedia', keterangan_operasional = 'Standby di Batching Plant'")
    conn.execute("PRAGMA foreign_keys = ON")


class SettingService:
    """Service layer untuk pengaturan aplikasi, backup, restore, dan database maintenance"""

    def __init__(self, setting_repo: Optional[SettingRepository] = None):
        self.setting_repo = setting_repo or SettingRepository()

    def get_pengaturan(self, kunci: str, default: str = "") -> str:
        return self.setting_repo.get(kunci, default)

    def set_pengaturan(self, kunci: str, nilai: str):
        self.setting_repo.set(kunci, str(nilai))

    def get_settings(self) -> Dict[str, str]:
        return self.setting_repo.get_all()

    def save_setting(self, kunci: str, nilai: str):
        self.set_pengaturan(kunci, nilai)

    @staticmethod
    def get_default_backup_dir() -> str:
        """Direktori folder backup yang mudah diakses pengguna (Documents/AKP_Beton_Backup)"""
        docs_dir = os.path.join(os.path.expanduser("~"), "Documents", "AKP_Beton_Backup")
        try:
            os.makedirs(docs_dir, exist_ok=True)
            return docs_dir
        except Exception:
            fallback = os.path.join(os.path.expanduser("~"), "AKP_Beton_Backup")
            os.makedirs(fallback, exist_ok=True)
            return fallback

    def backup_db(self, destination_filepath: str) -> Tuple[bool, str]:
        """
        Membuat salinan cadangan file database SQLite menggunakan SQLite Online Backup API.
        Memastikan seluruh transaksi di WAL tersimpan penuh dan file backup berstatus normal.
        """
        try:
            source_path = get_db_path()
            if not os.path.exists(source_path):
                return False, "File database sumber tidak ditemukan."

            if not destination_filepath.lower().endswith(".db"):
                destination_filepath += ".db"

            dest_dir = os.path.dirname(os.path.abspath(destination_filepath))
            if dest_dir:
                os.makedirs(dest_dir, exist_ok=True)

            with get_connection() as src_conn:
                try:
                    src_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except Exception:
                    pass

                dest_conn = sqlite3.connect(destination_filepath)
                try:
                    src_conn.backup(dest_conn)
                finally:
                    dest_conn.close()

            try:
                import ctypes
                ctypes.windll.kernel32.SetFileAttributesW(os.path.abspath(destination_filepath), 0x80)
            except Exception:
                pass

            return True, f"Database berhasil dicadangkan ke:\n{destination_filepath}"
        except Exception as e:
            return False, f"Gagal membuat cadangan database: {str(e)}"

    def restore_db(self, source_filepath: str) -> Tuple[bool, str]:
        """
        Merestore database dari file cadangan SQLite secara aman menggunakan SQLite Backup API.
        Memverifikasi integritas file backup sebelum menimpa database aktif.
        """
        try:
            if not os.path.exists(source_filepath):
                return False, "File cadangan sumber tidak ditemukan."

            # 1. Verifikasi integritas file cadangan
            test_conn = sqlite3.connect(source_filepath)
            try:
                cur = test_conn.cursor()
                cur.execute("PRAGMA integrity_check")
                res = cur.fetchone()
                if not res or res[0] != "ok":
                    return False, f"File cadangan rusak atau tidak valid ({res[0] if res else 'kosong'})."
            finally:
                test_conn.close()

            target_path = get_db_path()
            target_dir = os.path.dirname(os.path.abspath(target_path))
            os.makedirs(target_dir, exist_ok=True)

            # 2. Restore menggunakan SQLite Backup API ke target database aktif
            src_conn = sqlite3.connect(source_filepath)
            try:
                with get_connection() as target_conn:
                    try:
                        target_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    except Exception:
                        pass
                    src_conn.backup(target_conn)
                    try:
                        target_conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                    except Exception:
                        pass
            finally:
                src_conn.close()

            return True, "Database berhasil dipulihkan dari file cadangan."
        except Exception as e:
            return False, f"Gagal memulihkan database: {str(e)}"

    def reset_data_operasional(self) -> Tuple[bool, str]:
        """
        Mereset data keuangan operasional harian (kas kantor, log stok, gaji, saldo kas) ke nol.
        Master data, proyek, invoice, riwayat pengiriman cor, dan piutang proyek tetap tersimpan.
        """
        try:
            with get_connection() as conn:
                conn.execute("PRAGMA foreign_keys = OFF")
                cursor = conn.cursor()
                tables = [
                    "kas_kantor",
                    "saldo_kas",
                    "gaji_karyawan",
                    "pembayaran_semen_cicilan",
                    "pembayaran_semen",
                    "stok_masuk",
                    "user_stok_log",
                    "material_pembuangan"
                ]
                for tbl in tables:
                    cursor.execute(f"DELETE FROM {tbl}")

                cursor.execute("UPDATE material SET stok_saat_ini = 0")
                cursor.execute("UPDATE user_material_stok SET stok_saat_ini = 0")
                cursor.execute("DELETE FROM user_stok_log")
                cursor.execute("UPDATE kendaraan SET status = 'tersedia', keterangan_operasional = 'Standby di Batching Plant'")
                conn.execute("PRAGMA foreign_keys = ON")
                conn.commit()
            return True, "Data keuangan kas kantor dan penerimaan stok berhasil di-reset ke nol. Master data, proyek, riwayat pengiriman cor, dan piutang proyek tetap aman tersimpan."
        except Exception as e:
            return False, f"Gagal mereset data operasional: {str(e)}"

    def reset_data_transaksi(self) -> Tuple[bool, str]:
        return self.reset_data_operasional()

    def reset_database_factory(
        self,
        seed_default_fn: Optional[Callable[[], None]] = None,
        sync_kode_beton_fn: Optional[Callable[[], Any]] = None
    ) -> Tuple[bool, str]:
        """
        Mereset database ke kondisi awal operasional.
        Membersihkan seluruh transaksi dan mengosongkan pergerakan kas & stok.
        """
        try:
            with get_connection() as conn:
                clear_all_transactions(conn)
                conn.execute("PRAGMA foreign_keys = OFF")
                cursor = conn.cursor()
                cursor.execute("DELETE FROM proyek")
                cursor.execute("DELETE FROM kendaraan")
                conn.execute("PRAGMA foreign_keys = ON")
                conn.commit()

            if seed_default_fn:
                seed_default_fn()
            if sync_kode_beton_fn:
                sync_kode_beton_fn()

            return True, "Database berhasil di-reset ke kondisi awal (seluruh transaksi dikosongkan, perubahan master harga material & mutu beton tetap tersimpan permanen)."
        except Exception as e:
            return False, f"Gagal mereset database: {str(e)}"

