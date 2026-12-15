"""
AKP-HEIMA-BETON - Mutu Beton Service
Menangani kalkulasi HPP, margin laba, resep campuran beton, dan master mutu beton.
"""

from typing import List, Dict, Any, Optional, Tuple, Callable
from infrastructure.database.repositories.mutu_beton_repository import MutuBetonRepository


class MutuBetonService:
    def __init__(self, repository: Optional[MutuBetonRepository] = None,
                 preview_kebutuhan_fn: Optional[Callable] = None,
                 tabel_standar: Optional[Dict[str, Any]] = None):
        self.repository = repository or MutuBetonRepository()
        self.preview_kebutuhan_fn = preview_kebutuhan_fn
        self.tabel_standar = tabel_standar or {}

    def calculate_mutu_hpp(self, mutu_id: int) -> Dict[str, Any]:
        """Menghitung rincian HPP 1 m3 mutu beton berdasarkan harga beli material terkini"""
        mutu = self.repository.get_by_id(mutu_id)
        biaya_ops = float(mutu.get("biaya_operasional_per_m3") or 0) if mutu else 0.0
        harga_jual = float(mutu.get("harga_jual_per_m3") or 0) if mutu else 0.0

        resep_rows = self.repository.get_resep_by_mutu_id(mutu_id)
        breakdown = []
        total_material_cost = 0.0
        for r in resep_rows:
            qty = float(r.get("jumlah_per_m3") or 0)
            price = float(r.get("harga_beli_terbaru") or 0)
            sub = qty * price
            total_material_cost += sub
            breakdown.append({
                "material": r.get("material_nama") or "",
                "satuan": r.get("material_satuan") or "",
                "qty_per_m3": qty,
                "harga_beli": price,
                "subtotal": sub
            })

        total_hpp = total_material_cost + biaya_ops
        laba = harga_jual - total_hpp
        margin_pct = ((laba / harga_jual) * 100.0) if harga_jual > 0 else 0.0

        return {
            "total_material_cost": total_material_cost,
            "biaya_operasional": biaya_ops,
            "hpp_per_m3": total_hpp,
            "harga_jual_per_m3": harga_jual,
            "laba_per_m3": laba,
            "margin_persen": margin_pct,
            "breakdown": breakdown,
            "items": breakdown
        }

    def get_all(self) -> List[Dict[str, Any]]:
        rows = self.repository.get_all()
        for item in rows:
            calc = self.calculate_mutu_hpp(item["id"])
            item["hpp_per_m3"] = calc["hpp_per_m3"]
            h_jual = float(item.get("harga_jual_per_m3") or 0)
            item["laba_per_m3"] = h_jual - calc["hpp_per_m3"]
            item["margin_persen"] = ((item["laba_per_m3"] / h_jual) * 100.0) if h_jual > 0 else 0.0

        def sort_key(item):
            code = item.get("kode", "")
            if code in self.tabel_standar:
                return (0, self.tabel_standar[code].get("urutan", 99))
            if code.upper().startswith("K-"):
                try:
                    num = int(code.upper().replace("K-", "").strip())
                    return (1, num)
                except Exception:
                    pass
            return (2, code.lower())

        rows.sort(key=sort_key)
        return rows

    def get_resep_by_mutu_id(self, mutu_id: int) -> List[Dict[str, Any]]:
        return self.repository.get_resep_by_mutu_id(mutu_id)

    def save_mutu_beton_with_resep(self, kode: str, nama: str, keterangan: str, 
                                   resep_items: List[Dict[str, Any]], 
                                   harga_jual_per_m3: float = 0, 
                                   biaya_operasional_per_m3: float = 0,
                                   mutu_id: Optional[int] = None) -> int:
        if mutu_id:
            self.repository.update(
                mutu_id=mutu_id,
                kode=kode,
                nama=nama,
                keterangan=keterangan,
                harga_jual_per_m3=harga_jual_per_m3,
                biaya_operasional_per_m3=biaya_operasional_per_m3
            )
            target_mutu_id = mutu_id
        else:
            target_mutu_id = self.repository.insert(
                kode=kode,
                nama=nama,
                keterangan=keterangan,
                harga_jual_per_m3=harga_jual_per_m3,
                biaya_operasional_per_m3=biaya_operasional_per_m3
            )

        self.repository.replace_resep_items(target_mutu_id, resep_items)
        return target_mutu_id

    def delete_mutu_beton(self, mutu_id: int) -> Tuple[bool, str]:
        if self.repository.is_referenced_in_pengiriman(mutu_id):
            return False, "Mutu beton tidak dapat dihapus karena sudah ada riwayat pengiriman yang menggunakannya."
        self.repository.delete(mutu_id)
        return True, "Mutu beton berhasil dihapus."

    def hitung_komposisi_beton(self, kode_mutu: str, volume_m3: float) -> Dict[str, Any]:
        if volume_m3 <= 0:
            raise ValueError("Volume beton harus lebih besar dari 0.")

        if kode_mutu in self.tabel_standar:
            base = self.tabel_standar[kode_mutu]
            mat_calc = {}
            for mat_name, base_qty in base["resep"].items():
                mat_calc[mat_name] = round(base_qty * volume_m3, 2)
                
            return {
                "kode": kode_mutu,
                "nama": base["nama"],
                "volume_m3": volume_m3,
                "material": mat_calc
            }
        else:
            row = self.repository.get_by_kode(kode_mutu)
            if not row:
                raise ValueError(f"Mutu beton '{kode_mutu}' tidak ditemukan dalam sistem.")
            mutu_id = row["id"]
            if self.preview_kebutuhan_fn:
                preview = self.preview_kebutuhan_fn(mutu_id, volume_m3)
                return {
                    "kode": kode_mutu,
                    "nama": row["nama"],
                    "volume_m3": volume_m3,
                    "material": {item["material_nama"]: round(item["kebutuhan"], 2) for item in preview}
                }
            resep = self.get_resep_by_mutu_id(mutu_id)
            return {
                "kode": kode_mutu,
                "nama": row["nama"],
                "volume_m3": volume_m3,
                "material": {item["material_nama"]: round(float(item["jumlah_per_m3"] or 0) * volume_m3, 2) for item in resep}
            }
