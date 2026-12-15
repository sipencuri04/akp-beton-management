from typing import List, Dict, Any, Optional
from infrastructure.database.connection import get_connection


class UserRepository:
    """Repository untuk manajemen data pengguna dan akun di SQLite"""

    def get_all(self) -> List[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT id, username, nama_lengkap, role, is_active, last_login, created_at
                FROM users
                ORDER BY id ASC
            """)
            users = []
            for r in cursor.fetchall():
                u = dict(r)
                if not u.get("role"):
                    u["role"] = "Administrator" if u.get("username") == "admin" else "Operator"
                users.append(u)
            return users

    def get_by_id(self, user_id: int) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (username.strip(),))
            row = cursor.fetchone()
            return dict(row) if row else None

    def count_active(self, exclude_id: Optional[int] = None) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            if exclude_id:
                cursor.execute("SELECT COUNT(*) FROM users WHERE is_active = 1 AND id != ?", (exclude_id,))
            else:
                cursor.execute("SELECT COUNT(*) FROM users WHERE is_active = 1")
            return cursor.fetchone()[0]

    def create(
        self,
        username: str,
        password_hash: str,
        nama_lengkap: str,
        role: str = "Operator",
        is_active: int = 1
    ) -> int:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO users (username, password_hash, nama_lengkap, role, is_active)
                VALUES (?, ?, ?, ?, ?)
            """, (username.strip(), password_hash, nama_lengkap.strip(), role.strip(), is_active))
            new_user_id = cursor.lastrowid

            # Inisialisasi stok individual untuk user baru (dari stok global saat ini)
            cursor.execute("SELECT id, stok_saat_ini FROM material")
            all_mats = cursor.fetchall()
            for mat in all_mats:
                cursor.execute("""
                INSERT OR IGNORE INTO user_material_stok (user_id, material_id, stok_saat_ini)
                VALUES (?, ?, ?)
                """, (new_user_id, mat["id"], float(mat["stok_saat_ini"] or 0)))

            conn.commit()
            return new_user_id

    def update(
        self,
        user_id: int,
        nama_lengkap: str,
        is_active: int,
        role: Optional[str] = None
    ) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            if role:
                cursor.execute("""
                    UPDATE users SET nama_lengkap = ?, is_active = ?, role = ?
                    WHERE id = ?
                """, (nama_lengkap.strip(), is_active, role.strip(), user_id))
            else:
                cursor.execute("""
                    UPDATE users SET nama_lengkap = ?, is_active = ?
                    WHERE id = ?
                """, (nama_lengkap.strip(), is_active, user_id))
            conn.commit()
            return cursor.rowcount > 0

    def update_password(self, user_id: int, password_hash: str) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user_id))
            conn.commit()
            return cursor.rowcount > 0

    def update_last_login(self, user_id: int, last_login_str: str) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET last_login = ? WHERE id = ?", (last_login_str, user_id))
            conn.commit()
            return cursor.rowcount > 0

    def delete(self, user_id: int) -> bool:
        with get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
            return cursor.rowcount > 0
