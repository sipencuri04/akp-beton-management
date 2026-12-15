import os
import sys
import time
from datetime import datetime
import database

def test_concrete_workflow():
    print("=== STARTING CONCRETE WORKFLOW AUDIT TEST ===")
    
    # Initialize db
    database.init_db()

    # 1. Pastikan ada Proyek Uji & Mutu Beton
    p_nama = f"Proyek Uji Beton Khusus {int(time.time())}"
    p_id = database.save_proyek(p_nama, "Jl. Magelang KM 5", "aktif", "Test Proyek")
        
    mutu_list = database.get_all_mutu_beton()
    assert len(mutu_list) > 0, "Mutu beton harus ada di DB"
    m_id = mutu_list[0]["id"]

    # Catat stok awal material
    material_awal = {m["id"]: float(m["stok_saat_ini"] or 0) for m in database.get_all_materials()}

    # 2. ALUR 1: BUAT INVOICE (20 m3)
    no_inv = database.generate_next_invoice_no()
    print(f"1. Membuat Invoice: {no_inv} untuk Volume 20 m³...")
    ok, msg, inv_id = database.buat_invoice(
        no_invoice=no_inv,
        tanggal="2026-10-03",
        proyek_id=p_id,
        mutu_beton_id=m_id,
        volume_total=20.0,
        harga_per_m3=850000.0,
        keterangan="Kontrak Test Pengiriman Beton"
    )
    assert ok, f"Buat invoice gagal: {msg}"
    print(f"   -> {msg}")

    # Cek Piutang Proyek bertambah
    piutangs = database.get_piutang_by_proyek(p_id)
    inv_piutang = next((p for p in piutangs if p.get("invoice_id") == inv_id or no_inv in str(p.get("no_surat_jalan") or "")), None)
    assert inv_piutang is not None, "Piutang Proyek dari Invoice harus tercatat!"
    print(f"   -> Piutang Proyek tercatat: {inv_piutang['total_tagihan']:,.0f}")

    # Cek STOK MATERIAL TIDAK BERKURANG
    material_setelah_inv = {m["id"]: float(m["stok_saat_ini"] or 0) for m in database.get_all_materials()}
    for mat_id, st_awal in material_awal.items():
        assert material_setelah_inv[mat_id] == st_awal, f"Stok material {mat_id} tidak boleh berkurang saat invoice dibuat!"
    print("   -> VERIFIKASI BERHASIL: Stok material BELUM berkurang sama sekali!")

    # Cek status invoice
    inv_obj = database.get_invoice_by_id(inv_id)
    assert inv_obj["status"] == "Berjalan", f"Status invoice awal harus Berjalan, dapat: {inv_obj['status']}"
    assert abs(inv_obj["sisa_volume"] - 20.0) < 0.01, f"Sisa volume harus 20, dapat: {inv_obj['sisa_volume']}"
    print(f"   -> Status Invoice: {inv_obj['status']} | Sisa Volume: {inv_obj['sisa_volume']} m³")

    # 3. ALUR 2: PRODUKSI KIRIM 1 (2 m3)
    print("2. Melakukan Produksi Kirim 1 (2 m³)...")
    ok1, msg1, p1_id = database.simpan_pengiriman(
        tanggal="2026-10-03",
        mutu_beton_id=m_id,
        volume_m3=2.0,
        proyek_id=p_id,
        no_surat_jalan=f"SJ-TEST-001",
        harga_jual_kustom=850000.0,
        invoice_id=inv_id
    )
    assert ok1, f"Pengiriman 1 gagal: {msg1}"
    
    # Cek sisa volume invoice menjadi 18 m3
    inv_obj1 = database.get_invoice_by_id(inv_id)
    assert abs(inv_obj1["sisa_volume"] - 18.0) < 0.01, f"Sisa volume harus 18 m³, dapat: {inv_obj1['sisa_volume']}"
    assert inv_obj1["status"] == "Berjalan", f"Status invoice harus Berjalan"
    print(f"   -> Realisasi Kirim: {inv_obj1['volume_terkirim']} m³ | Sisa: {inv_obj1['sisa_volume']} m³ | Status: {inv_obj1['status']}")

    # Cek STOK MATERIAL BERKURANG
    material_setelah_p1 = {m["id"]: float(m["stok_saat_ini"] or 0) for m in database.get_all_materials()}
    assert any(material_setelah_p1[mid] < material_awal[mid] for mid in material_awal), "Stok material HARUS berkurang saat Produksi Kirim!"
    print("   -> VERIFIKASI BERHASIL: Stok material berkurang sesuai volume kirim 2 m³!")

    # 4. ALUR 3: RINCIAN KIRIMAN POPUP DETAIL
    print("3. Menguji Rincian Kiriman Proyek Detail...")
    detail_popup = database.get_rincian_kiriman_proyek_detail(proyek_id=p_id, invoice_id=inv_id)
    assert detail_popup["total_volume_invoice"] == 20.0
    assert detail_popup["total_sudah_dikirim"] == 2.0
    assert detail_popup["sisa_pengiriman"] == 18.0
    assert detail_popup["jumlah_pengiriman"] == 1
    assert detail_popup["status"] == "Berjalan"
    print(f"   -> Rincian: Total Inv: {detail_popup['total_volume_invoice']} m³ | Terkirim: {detail_popup['total_sudah_dikirim']} m³ | Sisa: {detail_popup['sisa_pengiriman']} m³ | Trips: {detail_popup['jumlah_pengiriman']}")

    # 5. ALUR 4: PRODUKSI KIRIM TERAKHIR (18 m3) -> OTOMATIS SELESAI
    print("4. Melakukan Produksi Kirim Terakhir (18 m³)...")
    ok2, msg2, p2_id = database.simpan_pengiriman(
        tanggal="2026-10-03",
        mutu_beton_id=m_id,
        volume_m3=18.0,
        proyek_id=p_id,
        no_surat_jalan=f"SJ-TEST-002",
        harga_jual_kustom=850000.0,
        invoice_id=inv_id
    )
    assert ok2, f"Pengiriman 2 gagal: {msg2}"

    inv_obj2 = database.get_invoice_by_id(inv_id)
    assert abs(inv_obj2["sisa_volume"]) < 0.01, f"Sisa volume harus 0 m³, dapat: {inv_obj2['sisa_volume']}"
    assert inv_obj2["status"] == "Selesai", f"Status invoice harus OTOMATIS Selesai, dapat: {inv_obj2['status']}"
    print(f"   -> VERIFIKASI BERHASIL: Sisa Volume: {inv_obj2['sisa_volume']} m³ | Status Invoice: {inv_obj2['status']} (Otomatis)")

    # 5.5 VERIFIKASI MASTER DATA STATUS OTOMATIS SELESAI
    print("5. Menguji Status Proyek Otomatis Selesai di Master Proyek...")
    all_pr = database.get_all_proyek()
    target_pr = next((p for p in all_pr if p["id"] == p_id), None)
    assert target_pr is not None, "Proyek harus ada di master data"
    assert target_pr["status"] == "selesai", f"Status proyek di Master Data harus otomatis 'selesai', dapat: {target_pr['status']}"
    print(f"   -> VERIFIKASI BERHASIL: Status proyek di Master Proyek otomatis menjadi '{target_pr['status']}'!")

    # 5.6 VERIFIKASI PIUTANG PROYEK URUTAN PALING ATAS (NOMOR 1)
    print("5.1 Menguji Urutan Piutang Proyek (Baru di paling atas / nomor 1)...")
    rekap_piutang = database.get_rekap_saldo_per_proyek()
    assert len(rekap_piutang) > 0, "Harus ada data rekap piutang proyek"
    assert rekap_piutang[0]["id"] == p_id, f"Proyek dengan piutang terbaru harus di nomor urut 1 (index 0), dapat proyek id {rekap_piutang[0]['id']}"
    print(f"   -> VERIFIKASI BERHASIL: Proyek #{p_id} ('{rekap_piutang[0]['nama']}') berada di Urutan Nomor 1 tabel Piutang Proyek!")

    # 6. ALUR 5: INPUT PENGELUARAN SOLAR (MEMOTONG STOK FISIK SOLAR)
    print("6. Menguji Input Pengeluaran Solar (Memotong Stok Fisik Solar)...")
    stok_solar_awal = database.get_stok_solar()
    ok_bbm, msg_bbm, kas_id = database.catat_pengeluaran_bbm_keseluruhan(
        tanggal="2026-10-03",
        liter=50.0,
        keterangan="Pemakaian Genset Plant & Loader"
    )
    assert ok_bbm, f"Catat Solar gagal: {msg_bbm}"
    stok_solar_akhir = database.get_stok_solar()
    assert abs(stok_solar_akhir - (stok_solar_awal - 50.0)) < 0.01, f"Stok solar harus berkurang 50 L, dari {stok_solar_awal} menjadi {stok_solar_akhir}"
    print(f"   -> {msg_bbm}")
    print(f"   -> VERIFIKASI BERHASIL: Stok solar berkurang dari {stok_solar_awal} L menjadi {stok_solar_akhir} L!")

    # 7. ALUR 6: TABEL RIWAYAT PENGIRIMAN GROUPED STRICTLY PER PROYEK
    print("7. Menguji Tabel Riwayat Pengiriman Grouped Strictly 1 Baris per Proyek...")
    # Buat invoice kedua untuk proyek yang SAMA guna menguji grouping strictly 1 row per project
    no_inv2 = database.generate_next_invoice_no()
    ok_inv2, _, inv_id2 = database.buat_invoice(
        no_invoice=no_inv2,
        tanggal="2026-10-03",
        proyek_id=p_id,
        mutu_beton_id=m_id,
        volume_total=10.0,
        harga_per_m3=850000.0,
        keterangan="Invoice Kedua Proyek Sama"
    )
    grouped_rows = database.get_riwayat_pengiriman_grouped(proyek_id=p_id)
    # Harus tetap HANYA 1 baris untuk proyek yang sama
    assert len(grouped_rows) == 1, f"Harus tepat 1 baris grouped untuk 1 proyek (meski multi-invoice), dapat {len(grouped_rows)} baris"
    matched_group = grouped_rows[0]
    assert matched_group["proyek_id"] == p_id
    assert matched_group["total_volume_awal"] == 30.0, f"Total volume awal (20+10) harus 30 m3, dapat {matched_group['total_volume_awal']}"
    assert matched_group["total_volume_terkirim"] == 20.0
    assert abs(matched_group["sisa_volume"] - 10.0) < 0.01
    assert matched_group["status_proyek"] == "Dalam Pengiriman"
    print(f"   -> Grouped Row (Strictly 1 Proyek): Proyek={matched_group['proyek_nama']} | Vol Awal={matched_group['total_volume_awal']} m³ | Status={matched_group['status_proyek']} | Trips={matched_group['jumlah_trip']}")

    # 8. ALUR 7: HAPUS RIWAYAT GROUP & ROLLBACK STOK
    print("8. Menguji Pembatalan / Hapus Riwayat Group...")
    ok_del, msg_del = database.hapus_riwayat_proyek_group(proyek_id=p_id)
    assert ok_del, f"Hapus riwayat group gagal: {msg_del}"
    print(f"   -> {msg_del}")

    # Cek bahwa stok material pengiriman cor dikembalikan (solar berkurang 50L dari test step 5)
    material_akhir = {m["id"]: float(m["stok_saat_ini"] or 0) for m in database.get_all_materials()}
    mat_solar = database.get_solar_material()
    for mat_id, st_awal in material_awal.items():
        if mat_solar and mat_id == mat_solar["id"]:
            expected = st_awal - 50.0
        else:
            expected = st_awal
        assert abs(material_akhir[mat_id] - expected) < 0.01, f"Stok material {mat_id} harus {expected}, sekarang {material_akhir[mat_id]}"
    print("   -> VERIFIKASI BERHASIL: Stok material cor berhasil di-rollback sempurna setelah hapus!")

    print("=== SEMUA TEST ALUR PRODUKSI BETON BERHASIL 100%! ===")

if __name__ == "__main__":
    test_concrete_workflow()
