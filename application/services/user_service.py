import hashlib
import hmac
import secrets
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple

from infrastructure.database.repositories.user_repository import UserRepository


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Menghasilkan hash aman SHA-256 PBKDF2 dengan salt acak"""
    if not salt:
        salt = secrets.token_hex(16)
    pwd_hash = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100000).hex()
    return f"{salt}${pwd_hash}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Memverifikasi kecocokan password dengan hash tersimpan"""
    if not stored_hash or "$" not in stored_hash:
        return False
    try:
        salt, expected = stored_hash.split("$", 1)
        calculated = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), 100000).hex()
        return hmac.compare_digest(calculated, expected)
    except Exception:
        return False


class UserService:
    """Service layer untuk autentikasi dan manajemen akun pengguna"""

    def __init__(self, user_repo: Optional[UserRepository] = None):
        self.user_repo = user_repo or UserRepository()

    def hash_password(self, password: str, salt: Optional[str] = None) -> str:
        return hash_password(password, salt)

    def verify_password(self, password: str, stored_hash: str) -> bool:
        return verify_password(password, stored_hash)

    def authenticate_user(self, username: str, password: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """
        Memverifikasi login username dan password.
        Returns: (is_success, message, user_data)
        """
        clean_u = username.strip()
        if not clean_u:
            return False, "Username tidak boleh kosong.", None
        if not password:
            return False, "Password tidak boleh kosong.", None

        user = self.user_repo.get_by_username(clean_u)
        if not user:
            return False, "Username tidak ditemukan.", None

        if not user.get("is_active", 1):
            return False, "Akun ini telah dinonaktifkan. Hubungi pengelola sistem.", None

        if not verify_password(password, user.get("password_hash", "")):
            return False, "Password salah.", None

        # Update last_login
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.user_repo.update_last_login(user["id"], now_str)

        # Hilangkan password_hash dari objek session
        user.pop("password_hash", None)
        user["last_login"] = now_str
        return True, "Login berhasil.", user

    def get_all_users(self) -> List[Dict[str, Any]]:
        return self.user_repo.get_all()

    def create_user(
        self,
        username: str,
        password: str,
        nama_lengkap: str,
        role: str = "Operator",
        is_active: int = 1
    ) -> Tuple[bool, str]:
        u = username.strip()
        nama = nama_lengkap.strip()
        r = role.strip() if role else "Operator"
        if not u or not nama:
            return False, "Username dan Nama Lengkap wajib diisi."
        if len(password) < 4:
            return False, "Password minimal 4 karakter."

        if self.user_repo.get_by_username(u):
            return False, f"Username '{u}' sudah digunakan. Silakan pilih username lain."

        pwd_hash = hash_password(password)
        self.user_repo.create(
            username=u,
            password_hash=pwd_hash,
            nama_lengkap=nama,
            role=r,
            is_active=is_active
        )
        return True, f"Pengguna '{u}' berhasil didaftarkan. Stok material telah diinisialisasi."

    def update_user(
        self,
        user_id: int,
        nama_lengkap: str,
        is_active: int,
        role: Optional[str] = None
    ) -> Tuple[bool, str]:
        nama = nama_lengkap.strip()
        if not nama:
            return False, "Nama lengkap tidak boleh kosong."

        # Jika menonaktifkan, pastikan bukan satu-satunya user aktif
        if is_active == 0:
            if self.user_repo.count_active(exclude_id=user_id) == 0:
                return False, "Tidak dapat menonaktifkan satu-satunya pengguna aktif yang tersisa."

        self.user_repo.update(user_id=user_id, nama_lengkap=nama, is_active=is_active, role=role)
        return True, "Data pengguna berhasil diperbarui."

    def change_user_password(self, user_id: int, new_password: str) -> Tuple[bool, str]:
        if len(new_password) < 4:
            return False, "Password baru minimal 4 karakter."

        pwd_hash = hash_password(new_password)
        self.user_repo.update_password(user_id, pwd_hash)
        return True, "Password berhasil diperbarui."

    def delete_user(self, user_id: int) -> Tuple[bool, str]:
        if self.user_repo.count_active(exclude_id=user_id) == 0:
            return False, "Tidak dapat menghapus satu-satunya akun aktif yang tersisa."

        self.user_repo.delete(user_id)
        return True, "Pengguna berhasil dihapus."
