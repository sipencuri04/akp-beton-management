"""
AKP-HEIMA-BETON - Database Connection Infrastructure
Mengelola koneksi SQLite lokal, mode WAL, dan path database aman.
"""

import os
import sys
import sqlite3
from typing import Optional
from contextlib import contextmanager

# Nama file database default
DB_FILENAME = "akp_beton.db"


def get_secure_appdata_dir() -> str:
    """Direktori penyimpanan data tersembunyi & terproteksi di komputer client"""
    appdata = os.getenv('LOCALAPPDATA') or os.getenv('APPDATA')
    if not appdata:
        appdata = os.path.expanduser('~')
    secure_dir = os.path.join(appdata, 'AKPBetonData')
    os.makedirs(secure_dir, exist_ok=True)
    return secure_dir


def get_db_path() -> str:
    """
    Mengembalikan path file database.
    - Saat aplikasi berjalan sebagai executable di client (frozen):
      Database disimpan di direktori sistem AppData yang aman (%LOCALAPPDATA%\\AKPBetonData\\akp_storage.dat)
      dan disamarkan agar tidak dapat diakses / diedit langsung oleh pengguna dari folder aplikasi.
    - Saat mode pengembangan / unit test (non-frozen):
      Menggunakan path lokal proyek agar mudah dites dan dikembangkan.
    """
    # Dukung override nama file database (misal oleh test_suite.py: database.DB_FILENAME = 'test_akp_beton.db')
    db_mod = sys.modules.get('database')
    current_filename = getattr(db_mod, 'DB_FILENAME', DB_FILENAME) if db_mod else DB_FILENAME

    if getattr(sys, 'frozen', False):
        secure_dir = get_secure_appdata_dir()
        target_path = os.path.join(secure_dir, "akp_storage.dat")
        
        # Inisialisasi awal jika database belum ada di AppData client
        if not os.path.exists(target_path):
            exe_dir = os.path.dirname(sys.executable)
            meipass = getattr(sys, '_MEIPASS', '')
            candidates = [
                os.path.join(meipass, "akp_init.dat") if meipass else "",
                os.path.join(meipass, current_filename) if meipass else "",
                os.path.join(exe_dir, "_internal", "akp_init.dat"),
                os.path.join(exe_dir, "akp_init.dat"),
                os.path.join(exe_dir, current_filename),
            ]
            for c in candidates:
                if c and os.path.exists(c):
                    try:
                        import shutil
                        shutil.copy2(c, target_path)
                        try:
                            import ctypes
                            # Set atribut file hidden di Windows (FILE_ATTRIBUTE_HIDDEN = 0x02)
                            ctypes.windll.kernel32.SetFileAttributesW(target_path, 0x02)
                        except Exception:
                            pass
                        break
                    except Exception:
                        pass
        return target_path
    else:
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        return os.path.join(base_dir, current_filename)


@contextmanager
def get_connection():
    """Context manager koneksi SQLite dengan foreign keys aktif, WAL mode, synchronous=NORMAL, dan auto-close"""
    conn = sqlite3.connect(get_db_path(), timeout=20.0)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA cache_size = -64000")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()
