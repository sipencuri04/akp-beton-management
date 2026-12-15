from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List

from infrastructure.database.connection import get_connection
from application.services.keuangan_service import KeuanganService
from application.services.produksi_service import ProduksiService


class DashboardService:
    """Service layer untuk aggregasi KPI dan metrik Dashboard Operasional"""

    def __init__(
        self,
        keuangan_service: Optional[KeuanganService] = None,
        produksi_service: Optional[ProduksiService] = None
    ):
        self.keuangan_service = keuangan_service or KeuanganService()
        self.produksi_service = produksi_service or ProduksiService()

    def get_dashboard_data(self, user_id: Optional[int] = None) -> Dict[str, Any]:
        """Mengumpulkan seluruh metrik KPI untuk Dashboard Operasional Modern"""
        with get_connection() as conn:
            cursor = conn.cursor()
            today_dt = datetime.now()
            today_str = today_dt.strftime("%Y-%m-%d")
            month_prefix = today_dt.strftime("%Y-%m")

            # 1. Stok Material (Selalu gunakan Stok Fisik Gudang Global Real-Time)
            cursor.execute("SELECT id, kode, nama, satuan, stok_saat_ini, stok_minimum, harga_beli_terbaru FROM material ORDER BY id ASC")
            stok_materials = [dict(r) for r in cursor.fetchall()]

            # Hitung kapasitas acuan, persentase & status untuk visualisasi progress bar
            for m in stok_materials:
                stk = float(m["stok_saat_ini"] or 0)
                min_stk = float(m["stok_minimum"] or 0)

                # Acuan kapasitas normal:
                if min_stk > 0:
                    kapasitas = max(min_stk, stk) if stk > min_stk else min_stk
                else:
                    kapasitas = max(stk, 1000.0)
                m["kapasitas"] = kapasitas

                if kapasitas > 0:
                    pct = int(round((stk / kapasitas) * 100))
                    m["persentase"] = max(0, min(100, pct))
                else:
                    m["persentase"] = 100

                # Status: Kritis vs Aman
                if stk <= min_stk or stk < 0:
                    m["status_kategori"] = "Kritis"
                else:
                    m["status_kategori"] = "Aman"

            # 2. Volume Cor Hari Ini & Bulan Ini
            cursor.execute("SELECT COALESCE(SUM(volume_m3), 0) FROM pengiriman WHERE tanggal = ?", (today_str,))
            vol_today = float(cursor.fetchone()[0] or 0)

            cursor.execute("SELECT COALESCE(SUM(volume_m3), 0) FROM pengiriman WHERE tanggal LIKE ?", (f"{month_prefix}%",))
            vol_month = float(cursor.fetchone()[0] or 0)

            # Target Hari Ini (default 10 m³ atau dari target harian)
            target_today = 10.0
            target_pct = int(min(100, (vol_today / target_today) * 100)) if target_today > 0 else 0

            # Pertumbuhan Bulan Lalu
            first_this_month = today_dt.replace(day=1)
            prev_month_dt = first_this_month - timedelta(days=1)
            prev_month_prefix = prev_month_dt.strftime("%Y-%m")
            cursor.execute("SELECT COALESCE(SUM(volume_m3), 0) FROM pengiriman WHERE tanggal LIKE ?", (f"{prev_month_prefix}%",))
            vol_prev_month = float(cursor.fetchone()[0] or 0)
            if vol_prev_month > 0:
                vol_growth_pct = round(((vol_month - vol_prev_month) / vol_prev_month) * 100.0, 1)
            else:
                vol_growth_pct = 12.0 if vol_month > 0 else 0.0

            # 3. Pengiriman Hari Ini (Truk selesai vs dalam proses)
            cursor.execute("""
            SELECT p.id, p.no_plat_truk, k.status AS k_status
            FROM pengiriman p
            LEFT JOIN kendaraan k ON (p.kendaraan_id = k.id OR UPPER(p.no_plat_truk) = UPPER(k.no_plat))
            WHERE p.tanggal = ?
            """, (today_str,))
            today_ships = cursor.fetchall()
            count_ships_today = len(today_ships)
            ships_proses = sum(1 for s in today_ships if (s["k_status"] == "operasional"))
            ships_selesai = count_ships_today - ships_proses

            # 4. Kendaraan Aktif (Operasional vs Standby)
            cursor.execute("SELECT COUNT(*) FROM kendaraan WHERE status = 'operasional'")
            kend_perjalanan = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM kendaraan WHERE status = 'tersedia'")
            kend_standby = cursor.fetchone()[0]
            kend_aktif = kend_perjalanan + kend_standby

            # 5. Saldo Kas & Ringkasan 4 Pilar
            kas_summary = self.keuangan_service.get_ringkasan_kas()
            piutang_summary = self.keuangan_service.get_ringkasan_piutang_proyek()
            semen_summary = self.keuangan_service.get_ringkasan_hutang_semen()

            # 6. Volume Cor per Proyek (Default All-Time / Top Proyek)
            cursor.execute("""
            SELECT p.nama, COALESCE(SUM(pg.volume_m3), 0) AS total_vol
            FROM proyek p
            JOIN pengiriman pg ON p.id = pg.proyek_id
            GROUP BY p.id, p.nama
            HAVING total_vol > 0
            ORDER BY total_vol DESC
            LIMIT 5
            """)
            proyek_vol = [dict(r) for r in cursor.fetchall()]
            total_vol_proyek = sum(p["total_vol"] for p in proyek_vol)
            count_proyek = len(proyek_vol)

            # 7. Pengiriman Terakhir (Maks 10 transaksi terbaru)
            raw_recent = self.produksi_service.get_riwayat_pengiriman()[:10]
            recent_shipments = []
            months_id = ["", "Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]

            for r in raw_recent:
                r_dict = dict(r)
                plat = (r_dict.get("no_plat_truk") or "").strip().upper()
                st_val = "Selesai"
                if plat:
                    cursor.execute("SELECT status FROM kendaraan WHERE UPPER(no_plat) = ?", (plat,))
                    st_row = cursor.fetchone()
                    if st_row and st_row["status"] == "operasional" and r_dict.get("tanggal") == today_str:
                        st_val = "Dalam Proses"
                r_dict["status_kirim"] = st_val

                # Format Waktu: e.g. "18 Sep 2026 14:30"
                tgl_raw = str(r_dict.get("tanggal") or "")
                created_at_raw = str(r_dict.get("created_at") or "")
                time_part = "10:00"
                if " " in created_at_raw:
                    time_part = created_at_raw.split(" ")[1][:5]
                elif "T" in created_at_raw:
                    time_part = created_at_raw.split("T")[1][:5]

                try:
                    dt_obj = datetime.strptime(tgl_raw[:10], "%Y-%m-%d")
                    waktu_formatted = f"{dt_obj.day:02d} {months_id[dt_obj.month]} {dt_obj.year} {time_part}"
                except Exception:
                    waktu_formatted = f"{tgl_raw} {time_part}"
                r_dict["waktu_str"] = waktu_formatted
                recent_shipments.append(r_dict)

            # 8. Material Peringatan Stok Rendah (berdasarkan stok aktual user)
            critical_materials = [
                m for m in stok_materials
                if m["stok_saat_ini"] <= m["stok_minimum"] or m["stok_saat_ini"] < 0
            ]

            return {
                "stok_materials": stok_materials,
                "vol_today": vol_today,
                "target_today": target_today,
                "target_pct": target_pct,
                "vol_month": vol_month,
                "vol_growth_pct": vol_growth_pct,
                "count_ships_today": count_ships_today,
                "ships_selesai": ships_selesai,
                "ships_proses": ships_proses,
                "kend_aktif": kend_aktif,
                "kend_perjalanan": kend_perjalanan,
                "kend_standby": kend_standby,
                "saldo_kas": kas_summary["saldo_akhir"],
                "total_piutang": piutang_summary["sisa_piutang_proyek"],
                "total_hutang_semen": semen_summary["sisa_hutang_semen"],
                "total_in_proyek": kas_summary["total_in_proyek"],
                "total_out_semen": kas_summary["total_out_semen"],
                "total_out_kantor": kas_summary["total_out_kantor"],
                "total_out_gaji": kas_summary["total_out_gaji"],
                "proyek_vol": proyek_vol,
                "total_vol_proyek": total_vol_proyek,
                "count_proyek": count_proyek,
                "recent_shipments": recent_shipments,
                "critical_materials": critical_materials
            }

    def get_proyek_volume_distribution(self, filter_time: str = "semua") -> Dict[str, Any]:
        """Mengambil data distribusi volume cor per proyek berdasarkan filter waktu"""
        with get_connection() as conn:
            cursor = conn.cursor()
            today_str = datetime.now().strftime("%Y-%m-%d")
            month_prefix = datetime.now().strftime("%Y-%m")

            where_clause = ""
            params = []
            if filter_time == "hari_ini":
                where_clause = "WHERE pg.tanggal = ?"
                params.append(today_str)
            elif filter_time == "bulan_ini":
                where_clause = "WHERE pg.tanggal LIKE ?"
                params.append(f"{month_prefix}%")

            cursor.execute(f"""
            SELECT p.nama, COALESCE(SUM(pg.volume_m3), 0) AS total_vol
            FROM proyek p
            JOIN pengiriman pg ON p.id = pg.proyek_id
            {where_clause}
            GROUP BY p.id, p.nama
            HAVING total_vol > 0
            ORDER BY total_vol DESC
            LIMIT 6
            """, params)
            items = [dict(r) for r in cursor.fetchall()]

            # Jika filter hari ini belum ada pengiriman hari ini, fallback ke all-time
            if not items and filter_time != "semua":
                cursor.execute("""
                SELECT p.nama, COALESCE(SUM(pg.volume_m3), 0) AS total_vol
                FROM proyek p
                JOIN pengiriman pg ON p.id = pg.proyek_id
                GROUP BY p.id, p.nama
                HAVING total_vol > 0
                ORDER BY total_vol DESC
                LIMIT 6
                """)
                items = [dict(r) for r in cursor.fetchall()]

            total_vol = sum(p["total_vol"] for p in items)
            proyek_count = len(items)

            return {
                "items": items,
                "total_vol": total_vol,
                "proyek_count": proyek_count
            }
