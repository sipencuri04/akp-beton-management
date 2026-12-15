from typing import Dict, Optional
from infrastructure.database.connection import get_connection


class SettingRepository:
    """Repository untuk pengaturan umum (key-value store di tabel pengaturan)"""

    def get(self, kunci: str, default: str = "") -> str:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT nilai FROM pengaturan WHERE kunci = ?", (kunci,))
            row = cursor.fetchone()
            return str(row[0]) if row and row[0] is not None else default

    def set(self, kunci: str, nilai: str):
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO pengaturan (kunci, nilai) VALUES (?, ?)
                ON CONFLICT(kunci) DO UPDATE SET nilai = excluded.nilai
            """, (kunci, str(nilai)))
            conn.commit()

    def get_all(self) -> Dict[str, str]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT kunci, nilai FROM pengaturan")
            return {row[0]: row[1] for row in cursor.fetchall()}
