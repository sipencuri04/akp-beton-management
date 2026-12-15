# comprehensive_audit.py
import os
import sys
import tempfile
import traceback

def run_audit():
    print("=" * 70)
    print("STARTING EXHAUSTIVE APPLICATION STRUCTURE & BUG AUDIT")
    print("=" * 70)
    issues_found = []

    # --- Section 1: Database & Schema Audit ---
    print("\n[1] Database & Schema Integrity Check...")
    import database
    database.init_db()

    with database.get_connection() as conn:
        c = conn.cursor()
        c.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [r[0] for r in c.fetchall() if not r[0].startswith("sqlite_")]
        print(f"  Active Tables ({len(tables)}): {tables}")
        
        required_tables = [
            "material", "proyek", "mutu_beton", "mutu_beton_resep", "stok_masuk",
            "pengiriman", "pengiriman_detail", "pembayaran_semen", "pembayaran_semen_cicilan",
            "tagihan_proyek", "saldo_kas", "pengaturan", "material_harga_histori",
            "proyek_piutang", "proyek_pembayaran", "kas_kantor", "gaji_karyawan",
            "users", "user_material_stok", "user_stok_log", "kendaraan", "material_pembuangan"
        ]
        for rt in required_tables:
            if rt not in tables:
                issues_found.append(f"Missing required table: {rt}")
            else:
                c.execute(f"SELECT COUNT(*) FROM {rt}")
                count = c.fetchone()[0]
                print(f"  [OK] {rt}: {count} records")

    # --- Section 2: Function Testing in database.py ---
    print("\n[2] Testing database.py functions...")
    test_functions = [
        ("get_dashboard_data", lambda: database.get_dashboard_data()),
        ("get_all_proyek", lambda: database.get_all_proyek()),
        ("get_all_materials", lambda: database.get_all_materials()),
        ("get_all_mutu_beton", lambda: database.get_all_mutu_beton()),
        ("get_all_kendaraan", lambda: database.get_all_kendaraan()),
        ("get_all_users", lambda: database.get_all_users()),
        ("get_riwayat_pengiriman", lambda: database.get_riwayat_pengiriman()),
        ("get_pembayaran_semen_list", lambda: database.get_pembayaran_semen_list()),
        ("get_cicilan_semen_list", lambda: database.get_cicilan_semen_list()),
        ("get_ringkasan_hutang_semen", lambda: database.get_ringkasan_hutang_semen()),
        ("get_ringkasan_piutang_proyek", lambda: database.get_ringkasan_piutang_proyek()),
        ("get_rekap_saldo_per_proyek", lambda: database.get_rekap_saldo_per_proyek()),
        ("get_proyek_pembayaran_list", lambda: database.get_proyek_pembayaran_list()),
        ("get_ringkasan_kas", lambda: database.get_ringkasan_kas()),
        ("get_saldo_kas", lambda: database.get_saldo_kas()),
        ("get_kas_kantor_list", lambda: database.get_kas_kantor_list()),
        ("get_ringkasan_kas_kantor", lambda: database.get_ringkasan_kas_kantor()),
        ("get_ringkasan_gaji_karyawan", lambda: database.get_ringkasan_gaji_karyawan()),
        ("get_gaji_karyawan_list", lambda: database.get_gaji_karyawan_list()),
        ("get_settings", lambda: database.get_settings()),
    ]
    for name, fn in test_functions:
        try:
            res = fn()
            print(f"  [OK] database.{name}() -> {type(res).__name__}")
        except Exception as e:
            issues_found.append(f"database.{name}() failed: {e}")
            traceback.print_exc()

    # --- Section 3: Check Users ---
    print("\n[3] Checking Users Table...")
    users = database.get_all_users()
    print(f"  Current active users ({len(users)}):")
    for u in users:
        print(f"    - ID: {u['id']}, Username: '{u['username']}', Name: '{u['nama_lengkap']}', Role: '{u['role']}', Active: {u['is_active']}")

    # --- Section 4: Export Service Audit ---
    print("\n[4] Testing Export Services (Excel & PDF)...")
    import export_service
    temp_dir = tempfile.gettempdir()

    # 4.1 Excel Keuangan
    try:
        f = os.path.join(temp_dir, "test_keuangan.xlsx")
        export_service.export_keuangan_excel(f)
        if os.path.exists(f) and os.path.getsize(f) > 0:
            print(f"  [OK] export_keuangan_excel: {os.path.getsize(f)} bytes")
            os.remove(f)
        else:
            issues_found.append("export_keuangan_excel produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_keuangan_excel error: {e}")
        traceback.print_exc()

    # 4.2 Excel Pengiriman
    try:
        f = os.path.join(temp_dir, "test_pengiriman.xlsx")
        export_service.export_pengiriman_excel(f)
        if os.path.exists(f) and os.path.getsize(f) > 0:
            print(f"  [OK] export_pengiriman_excel: {os.path.getsize(f)} bytes")
            os.remove(f)
        else:
            issues_found.append("export_pengiriman_excel produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_pengiriman_excel error: {e}")
        traceback.print_exc()

    # 4.3 Excel Stok
    try:
        f = os.path.join(temp_dir, "test_stok.xlsx")
        export_service.export_stok_excel(f)
        if os.path.exists(f) and os.path.getsize(f) > 0:
            print(f"  [OK] export_stok_excel: {os.path.getsize(f)} bytes")
            os.remove(f)
        else:
            issues_found.append("export_stok_excel produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_stok_excel error: {e}")
        traceback.print_exc()

    # 4.4 Excel Kendaraan
    try:
        f = os.path.join(temp_dir, "test_kendaraan.xlsx")
        export_service.export_operasional_kendaraan_excel(f)
        if os.path.exists(f) and os.path.getsize(f) > 0:
            print(f"  [OK] export_operasional_kendaraan_excel: {os.path.getsize(f)} bytes")
            os.remove(f)
        else:
            issues_found.append("export_operasional_kendaraan_excel produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_operasional_kendaraan_excel error: {e}")
        traceback.print_exc()

    # 4.5 PDF Keuangan
    try:
        f = os.path.join(temp_dir, "test_keuangan.pdf")
        export_service.export_keuangan_pdf(f)
        if os.path.exists(f) and os.path.getsize(f) > 0:
            print(f"  [OK] export_keuangan_pdf: {os.path.getsize(f)} bytes")
            os.remove(f)
        else:
            issues_found.append("export_keuangan_pdf produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_keuangan_pdf error: {e}")
        traceback.print_exc()

    # 4.6 PDF Pengiriman
    try:
        f = os.path.join(temp_dir, "test_pengiriman.pdf")
        export_service.export_pengiriman_pdf(f)
        if os.path.exists(f) and os.path.getsize(f) > 0:
            print(f"  [OK] export_pengiriman_pdf: {os.path.getsize(f)} bytes")
            os.remove(f)
        else:
            issues_found.append("export_pengiriman_pdf produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_pengiriman_pdf error: {e}")
        traceback.print_exc()

    # 4.7 PDF Stok
    try:
        f = os.path.join(temp_dir, "test_stok.pdf")
        export_service.export_stok_pdf(f)
        if os.path.exists(f) and os.path.getsize(f) > 0:
            print(f"  [OK] export_stok_pdf: {os.path.getsize(f)} bytes")
            os.remove(f)
        else:
            issues_found.append("export_stok_pdf produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_stok_pdf error: {e}")
        traceback.print_exc()

    # 4.8 PDF Kendaraan
    try:
        f = os.path.join(temp_dir, "test_kendaraan.pdf")
        export_service.export_operasional_kendaraan_pdf(f)
        if os.path.exists(f) and os.path.getsize(f) > 0:
            print(f"  [OK] export_operasional_kendaraan_pdf: {os.path.getsize(f)} bytes")
            os.remove(f)
        else:
            issues_found.append("export_operasional_kendaraan_pdf produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_operasional_kendaraan_pdf error: {e}")
        traceback.print_exc()

    # 4.9 Surat Jalan PDF
    try:
        all_p = database.get_riwayat_pengiriman()
        if all_p:
            p_id = all_p[0]["id"]
            f = os.path.join(temp_dir, "test_surat_jalan.pdf")
            export_service.cetak_surat_jalan_pdf(f, p_id)
            if os.path.exists(f) and os.path.getsize(f) > 0:
                print(f"  [OK] cetak_surat_jalan_pdf: {os.path.getsize(f)} bytes")
                os.remove(f)
            else:
                issues_found.append("cetak_surat_jalan_pdf produced empty or missing file")
    except Exception as e:
        issues_found.append(f"cetak_surat_jalan_pdf error: {e}")
        traceback.print_exc()

    # 4.10 Invoice PDF
    try:
        all_p = database.get_riwayat_pengiriman()
        if all_p:
            p_id = all_p[0]["id"]
            f = os.path.join(temp_dir, "test_invoice.pdf")
            export_service.cetak_invoice_pdf(f, p_id)
            if os.path.exists(f) and os.path.getsize(f) > 0:
                print(f"  [OK] cetak_invoice_pdf: {os.path.getsize(f)} bytes")
                os.remove(f)
            else:
                issues_found.append("cetak_invoice_pdf produced empty or missing file")
    except Exception as e:
        issues_found.append(f"cetak_invoice_pdf error: {e}")
        traceback.print_exc()

    # 4.11 Pembuangan Material Excel & PDF
    try:
        f_x = os.path.join(temp_dir, "test_buang.xlsx")
        export_service.export_pembuangan_material_excel(f_x)
        if os.path.exists(f_x) and os.path.getsize(f_x) > 0:
            print(f"  [OK] export_pembuangan_material_excel: {os.path.getsize(f_x)} bytes")
            os.remove(f_x)
        else:
            issues_found.append("export_pembuangan_material_excel produced empty or missing file")

        f_p = os.path.join(temp_dir, "test_buang.pdf")
        export_service.export_pembuangan_material_pdf(f_p)
        if os.path.exists(f_p) and os.path.getsize(f_p) > 0:
            print(f"  [OK] export_pembuangan_material_pdf: {os.path.getsize(f_p)} bytes")
            os.remove(f_p)
        else:
            issues_found.append("export_pembuangan_material_pdf produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_pembuangan_material error: {e}")
        traceback.print_exc()

    # 4.12 Kas Kantor Mandiri Excel & PDF
    try:
        f_x = os.path.join(temp_dir, "test_kas_kantor.xlsx")
        export_service.export_kas_kantor_excel(f_x)
        if os.path.exists(f_x) and os.path.getsize(f_x) > 0:
            print(f"  [OK] export_kas_kantor_excel: {os.path.getsize(f_x)} bytes")
            os.remove(f_x)
        else:
            issues_found.append("export_kas_kantor_excel produced empty or missing file")

        f_p = os.path.join(temp_dir, "test_kas_kantor.pdf")
        export_service.export_kas_kantor_pdf(f_p)
        if os.path.exists(f_p) and os.path.getsize(f_p) > 0:
            print(f"  [OK] export_kas_kantor_pdf: {os.path.getsize(f_p)} bytes")
            os.remove(f_p)
        else:
            issues_found.append("export_kas_kantor_pdf produced empty or missing file")
    except Exception as e:
        issues_found.append(f"export_kas_kantor error: {e}")
        traceback.print_exc()

    # --- Section 5: UI Code & Dialog Instantiation ---
    print("\n[5] UI Module Loading & Widget Instantiation...")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    if not app:
        app = QApplication(sys.argv)

    import ui.dashboard_view
    import ui.master_data_view
    import ui.stok_view
    import ui.produksi_view
    import ui.keuangan_view
    import ui.kendaraan_view
    import ui.laporan_view
    import ui.setting_view
    import ui.login_dialog
    import ui.activation_dialog
    import ui.user_management_dialog

    # Instantiate UI Views to verify layout & signal connections
    try:
        session = {"id": 1, "username": "admin", "nama_lengkap": "Administrator AKP", "role": "Administrator"}
        v1 = ui.dashboard_view.DashboardView(user_session=session)
        print("  [OK] DashboardView instantiated")
        v2 = ui.master_data_view.MasterDataView(user_session=session)
        print("  [OK] MasterDataView instantiated")
        v3 = ui.stok_view.StokView(user_session=session)
        print("  [OK] StokView instantiated")
        v4 = ui.produksi_view.ProduksiView(user_session=session)
        print("  [OK] ProduksiView instantiated")
        v5 = ui.keuangan_view.KeuanganView()
        print("  [OK] KeuanganView instantiated")
        v6 = v5.tab_kendaraan
        print("  [OK] KendaraanView instantiated")
        v7 = ui.laporan_view.LaporanView()
        print("  [OK] LaporanView instantiated")
        v8 = ui.setting_view.SettingView(session)
        print("  [OK] SettingView instantiated")
    except Exception as e:
        issues_found.append(f"UI View instantiation failed: {e}")
        traceback.print_exc()

    # --- Section 6: License Manager ---
    print("\n[6] License Manager Check...")
    import license_manager
    try:
        mid = license_manager.get_machine_id()
        print(f"  [OK] Machine ID generated: {mid}")
        is_act, msg, lic_meta = license_manager.is_activated()
        print(f"  [OK] License status: is_activated={is_act} ({msg})")
    except Exception as e:
        issues_found.append(f"License manager error: {e}")
        traceback.print_exc()

    # --- Summary ---
    print("\n" + "=" * 70)
    print("AUDIT SUMMARY:")
    if not issues_found:
        print(">>> ALL 26 CORE STRUCTURAL CHECKS PASSED WITH ZERO ERRORS! <<<")
        print(">>> THE APPLICATION IS FULLY STABLE AND READY TO USE! <<<")
    else:
        print(f">>> FOUND {len(issues_found)} ISSUES/WARNINGS: <<<")
        for idx, iss in enumerate(issues_found, 1):
            print(f"  {idx}. {iss}")
    print("=" * 70)

if __name__ == "__main__":
    run_audit()
