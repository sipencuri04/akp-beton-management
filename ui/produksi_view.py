"""
Produksi & Pengiriman View untuk AKP Beton Desktop Application
Mengelola formulir invoice kontrak proyek, produksi kirim beton bertahap,
kalkulasi live POS HPP & Margin Laba, pemotongan stok fisik saat pengiriman,
riwayat pengiriman dengan tombol rincian Kiriman, status proyek otomatis,
dan pencatatan pengeluaran BBM operasional secara menyeluruh.
"""

import os
import re
import tempfile
from datetime import datetime
from typing import Optional, Dict, Any, List
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTabWidget, QPushButton, 
    QLabel, QFrame, QTableWidgetItem, QMessageBox, QDialog,
    QLineEdit, QComboBox, QDoubleSpinBox, QTextEdit, QDateEdit,
    QGridLayout, QHeaderView, QFileDialog, QListView, QSizePolicy, QScrollArea,
    QButtonGroup, QCheckBox, QCompleter, QRadioButton
)
from PySide6.QtCore import Qt, QDate, Signal, QStringListModel, QTimer
from components import (
    ModernTableWidget, SectionHeader, ModernDialog, confirm_dialog, BadgeLabel, StatCard,
    PrimaryButton, SecondaryButton, SuccessButton, DangerButton,
    TableEditButton, TableDeleteButton, TableDetailButton
)
import styles
import database
import export_service
from application.services.invoice_service import InvoiceService
from application.services.produksi_service import ProduksiService
from application.services.proyek_service import ProyekService
from application.services.mutu_beton_service import MutuBetonService

invoice_service = InvoiceService()
produksi_service = ProduksiService()
proyek_service = ProyekService()
mutu_beton_service = MutuBetonService()


# ==========================================
# 1. DIALOG FORM BUAT INVOICE KONTRAK
# ==========================================
class BuatInvoiceDialog(ModernDialog):
    """
    Formulir Pembuatan & Persetujuan (ACC) Invoice Kontrak Proyek
    Alur:
    - User mengisi data invoice (No Invoice, Tanggal, Proyek, Mutu Beton, Volume Kontrak m3, Harga per m3, Keterangan).
    - Tombol: OK dan Batal.
    - Saat user menekan OK:
      * Invoice disetujui (ACC).
      * Otomatis masuk ke Piutang Proyek di modul Keuangan.
      * Volume menjadi acuan kontrak yang harus dikirim ke proyek.
      * PENTING: STOK MATERIAL BELUM BERKURANG pada tahap ini.
    """
    def __init__(self, parent=None):
        super().__init__("Buat Invoice Kontrak Proyek", parent, min_width=580)
        self.proyek_list = proyek_service.get_all(only_active=True)
        self.mutu_list = mutu_beton_service.get_all()
        self.created_invoice_id = None
        self.init_form()

    def init_form(self):
        frame = QFrame()
        frame.setStyleSheet(f"""
            QFrame {{
                background-color: #FFFFFF;
                border: 1px solid {styles.COLOR_BORDER};
                border-radius: 8px;
                padding: 14px;
            }}
        """)
        grid = QGridLayout(frame)
        grid.setVerticalSpacing(12)
        grid.setHorizontalSpacing(12)
        grid.setColumnMinimumWidth(0, 150)

        # 1. No Invoice
        grid.addWidget(QLabel("No. Invoice:*"), 0, 0, Qt.AlignVCenter)
        self.txt_no_invoice = QLineEdit()
        self.txt_no_invoice.setText(invoice_service.generate_next_invoice_no())
        self.txt_no_invoice.setPlaceholderText("INV-YYYYMMDD-001")
        grid.addWidget(self.txt_no_invoice, 0, 1)

        # 2. Tanggal Invoice
        grid.addWidget(QLabel("Tanggal Invoice:*"), 1, 0, Qt.AlignVCenter)
        self.dt_tanggal = QDateEdit()
        self.dt_tanggal.setCalendarPopup(True)
        self.dt_tanggal.setDate(QDate.currentDate())
        self.dt_tanggal.setDisplayFormat("yyyy-MM-dd")
        self.dt_tanggal.dateChanged.connect(self.on_tanggal_changed)
        grid.addWidget(self.dt_tanggal, 1, 1)

        # 3. Proyek Tujuan
        grid.addWidget(QLabel("Proyek Tujuan:*"), 2, 0, Qt.AlignVCenter)
        pr_lay = QHBoxLayout()
        pr_lay.setSpacing(6)
        self.cb_proyek = QComboBox()
        self.cb_proyek.setView(QListView())
        self.cb_proyek.setEditable(True)
        self.cb_proyek.setInsertPolicy(QComboBox.NoInsert)
        for p in self.proyek_list:
            self.cb_proyek.addItem(f"{p['nama']} ({p.get('lokasi') or '-'})", p["id"])
        pr_lay.addWidget(self.cb_proyek, 1)

        btn_tambah_pr = SecondaryButton("+ Proyek")
        btn_tambah_pr.clicked.connect(self.quick_add_proyek)
        pr_lay.addWidget(btn_tambah_pr)
        grid.addLayout(pr_lay, 2, 1)

        # 4. Mutu Beton
        grid.addWidget(QLabel("Mutu Beton:*"), 3, 0, Qt.AlignVCenter)
        self.cb_mutu = QComboBox()
        self.cb_mutu.setView(QListView())
        for m in self.mutu_list:
            self.cb_mutu.addItem(f"{m['kode']} ({m.get('nama') or '-'})", m["id"])
        self.cb_mutu.currentIndexChanged.connect(self.on_mutu_selected)
        grid.addWidget(self.cb_mutu, 3, 1)

        # 5. Volume Total Kontrak (m3)
        grid.addWidget(QLabel("Volume Kontrak (m³):*"), 4, 0, Qt.AlignVCenter)
        self.spin_volume = QDoubleSpinBox()
        self.spin_volume.setRange(0.1, 100000.0)
        self.spin_volume.setDecimals(2)
        self.spin_volume.setValue(20.0)
        self.spin_volume.setGroupSeparatorShown(True)
        self.spin_volume.valueChanged.connect(self.update_live_calc)
        grid.addWidget(self.spin_volume, 4, 1)

        # 6. Harga Satuan Jual per m3
        grid.addWidget(QLabel("Harga Jual / m³ (Rp):*"), 5, 0, Qt.AlignVCenter)
        self.spin_harga = QDoubleSpinBox()
        self.spin_harga.setRange(0, 100_000_000)
        self.spin_harga.setDecimals(0)
        self.spin_harga.setSingleStep(10000)
        self.spin_harga.setValue(850000)
        self.spin_harga.setGroupSeparatorShown(True)
        self.spin_harga.valueChanged.connect(self.update_live_calc)
        grid.addWidget(self.spin_harga, 5, 1)

        # 7. Keterangan / Catatan
        grid.addWidget(QLabel("Keterangan / Lokasi:"), 6, 0, Qt.AlignVCenter)
        self.txt_keterangan = QLineEdit()
        self.txt_keterangan.setPlaceholderText("Catatan pengecoran / segmen proyek (opsional)")
        grid.addWidget(self.txt_keterangan, 6, 1)

        self.content_layout.addWidget(frame)

        # Live Summary Card
        self.card_total = StatCard("TOTAL NILAI KONTRAK INVOICE", "Rp 0", "Masuk ke Piutang Proyek saat disetujui", "#2563EB")
        self.content_layout.addWidget(self.card_total)

        # Info Box Alur
        lbl_info = QLabel(
            "💡 <b>Pemberitahuan Sistem:</b><br>"
            "Saat Anda menekan tombol <b>OK</b>, Invoice disetujui (ACC) dan otomatis dicatat ke <b>Piutang Proyek</b>. "
            "Stok material fisik <b>TIDAK AKAN BERKURANG</b> sampai Anda melakukan <b>Produksi Kirim</b> secara bertahap."
        )
        lbl_info.setStyleSheet(f"""
            background-color: {styles.COLOR_INFO_BG};
            color: {styles.COLOR_INFO};
            border: 1px solid #BAE6FD;
            border-radius: 6px;
            padding: 8px 12px;
            font-size: 11.5px;
        """)
        lbl_info.setWordWrap(True)
        self.content_layout.addWidget(lbl_info)

        # Button OK & Batal
        self.btn_save.setText("✅ OK (Setujui Invoice & Masuk Piutang)")
        self.btn_save.setStyleSheet(self.btn_save.styleSheet() + "font-weight: 700; font-size: 12px;")
        self.btn_save.clicked.connect(self.save)
        self.btn_cancel.setText("Batal")

        self.on_mutu_selected()
        self.update_live_calc()

    def on_tanggal_changed(self):
        tgl = self.dt_tanggal.date().toString("yyyy-MM-dd")
        cur_no = self.txt_no_invoice.text().strip()
        if not cur_no or cur_no.startswith("INV-"):
            self.txt_no_invoice.setText(invoice_service.generate_next_invoice_no(tgl))

    def on_mutu_selected(self):
        m_id = self.cb_mutu.currentData()
        if m_id:
            matched = next((m for m in self.mutu_list if m["id"] == m_id), None)
            if matched and float(matched.get("harga_jual_per_m3") or 0) > 0:
                self.spin_harga.setValue(float(matched["harga_jual_per_m3"]))
        self.update_live_calc()

    def update_live_calc(self):
        vol = self.spin_volume.value()
        harga = self.spin_harga.value()
        total = vol * harga
        self.card_total.update_value(styles.format_rupiah(total), f"{styles.format_number(vol, 2)} m³ × {styles.format_rupiah(harga)}")

    def quick_add_proyek(self):
        from ui.master_data_view import ProyekDialog
        curr_text = self.cb_proyek.currentText().strip()
        init_name = curr_text if curr_text and self.cb_proyek.findText(curr_text) < 0 else ""
        dlg = ProyekDialog(initial_nama=init_name, parent=self)
        if dlg.exec():
            self.proyek_list = proyek_service.get_all(only_active=True)
            self.cb_proyek.clear()
            for p in self.proyek_list:
                self.cb_proyek.addItem(f"{p['nama']} ({p.get('lokasi') or '-'})", p["id"])
            if self.proyek_list:
                target_id = getattr(dlg, "created_proyek_id", None)
                if target_id:
                    idx = self.cb_proyek.findData(target_id)
                    if idx >= 0:
                        self.cb_proyek.setCurrentIndex(idx)
                    else:
                        self.cb_proyek.setCurrentIndex(self.cb_proyek.count() - 1)
                else:
                    self.cb_proyek.setCurrentIndex(self.cb_proyek.count() - 1)

    def save(self):
        no_inv = self.txt_no_invoice.text().strip()
        tgl = self.dt_tanggal.date().toString("yyyy-MM-dd")
        p_id = self.cb_proyek.currentData()
        p_text = self.cb_proyek.currentText().strip()
        m_id = self.cb_mutu.currentData()
        vol = self.spin_volume.value()
        harga = self.spin_harga.value()
        ket = self.txt_keterangan.text().strip()

        if not no_inv:
            QMessageBox.warning(self, "Peringatan", "Nomor Invoice wajib diisi!")
            return

        if not p_id and p_text:
            try:
                p_id = proyek_service.save_proyek(nama=p_text, lokasi=ket or "Site", status="aktif", keterangan="Dibuat dari invoice")
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Gagal membuat proyek baru: {str(e)}")
                return

        if not p_id:
            QMessageBox.warning(self, "Peringatan", "Silakan pilih Proyek Tujuan!")
            return
        if not m_id:
            QMessageBox.warning(self, "Peringatan", "Silakan pilih Mutu Beton!")
            return
        if vol <= 0:
            QMessageBox.warning(self, "Peringatan", "Volume kontrak harus lebih besar dari 0 m³!")
            return
        if harga <= 0:
            QMessageBox.warning(self, "Peringatan", "Harga jual per m³ harus lebih besar dari Rp 0!")
            return

        parent_view = self.parent()
        uid = parent_view.current_user_id if (parent_view and hasattr(parent_view, "current_user_id")) else None

        ok, msg, inv_id = invoice_service.buat_invoice(
            no_invoice=no_inv,
            tanggal=tgl,
            proyek_id=p_id,
            mutu_beton_id=m_id,
            volume_total=vol,
            harga_per_m3=harga,
            keterangan=ket,
            user_id=uid
        )
        if ok:
            self.created_invoice_id = inv_id

            # Otomatis cetak dan buka Invoice PDF di Google Chrome
            try:
                temp_dir = os.path.join(tempfile.gettempdir(), "akp_invoice")
                os.makedirs(temp_dir, exist_ok=True)
                clean_name = re.sub(r'[\\/*?:"<>| ]', '_', str(no_inv))
                filepath = os.path.join(temp_dir, f"Invoice_{clean_name}.pdf")
                try:
                    if os.path.exists(filepath):
                        with open(filepath, "a"): pass
                except (PermissionError, OSError):
                    filepath = os.path.join(temp_dir, f"Invoice_{clean_name}_{datetime.now().strftime('%H%M%S')}.pdf")

                ok_pdf, res_pdf = export_service.cetak_invoice_pdf(filepath, invoice_id=inv_id)
                if ok_pdf:
                    export_service.open_pdf_document(filepath)
            except Exception as e_pdf:
                print("Gagal auto-print invoice:", e_pdf)

            QMessageBox.information(
                self, 
                "Invoice Disetujui (ACC)", 
                f"{msg}\n\n📄 Dokumen Invoice otomatis dibuka di Google Chrome untuk dicetak."
            )
            self.accept()
        else:
            QMessageBox.critical(self, "Gagal Membuat Invoice", msg)


# ==========================================
# ==========================================
# 2. DIALOG INPUT PENGELUARAN SOLAR (BBM)
# ==========================================
class InputPengeluaranBBMDialog(ModernDialog):
    """
    Formulir Pengeluaran / Pemakaian BBM Solar:
    - Hanya mengisi Tanggal, Jumlah Liter, dan Keperluan/Buat apa.
    - Tanpa harga/nominal rupiah dan tidak masuk ke kas kantor.
    - Langsung memotong stok material fisik Solar di gudang/tangki.
    """
    def __init__(self, parent=None):
        super().__init__("Input Pengeluaran Solar (BBM)", parent, min_width=500)
        self.init_form()

    def init_form(self):
        # Ambil stok solar saat ini
        stok_solar = database.get_stok_solar()

        # Banner Sisa Stok Solar
        stk_box = QFrame()
        stk_box.setStyleSheet(f"""
            QFrame {{
                background-color: #F0FDF4;
                border: 1px solid #86EFAC;
                border-radius: 8px;
                padding: 10px 14px;
            }}
        """)
        stk_lay = QHBoxLayout(stk_box)
        stk_lay.setContentsMargins(4, 2, 4, 2)
        lbl_stk_info = QLabel(f"⛽ <b>Sisa Stok Solar Saat Ini:</b> <span style='font-size: 13px; color: #15803D;'><b>{styles.format_number(stok_solar, 1)} Liter</b></span>")
        lbl_stk_info.setStyleSheet("font-size: 12px; color: #166534;")
        stk_lay.addWidget(lbl_stk_info)
        self.content_layout.addWidget(stk_box)
        self.content_layout.addSpacing(6)

        frame = QFrame()
        frame.setStyleSheet(f"""
            QFrame {{
                background-color: #FFFFFF;
                border: 1px solid {styles.COLOR_BORDER};
                border-radius: 8px;
                padding: 14px;
            }}
        """)
        grid = QGridLayout(frame)
        grid.setVerticalSpacing(12)
        grid.setHorizontalSpacing(12)
        grid.setColumnMinimumWidth(0, 150)

        # 1. Tanggal
        grid.addWidget(QLabel("Tanggal Pengeluaran:*"), 0, 0, Qt.AlignVCenter)
        self.dt_tanggal = QDateEdit()
        self.dt_tanggal.setCalendarPopup(True)
        self.dt_tanggal.setDate(QDate.currentDate())
        self.dt_tanggal.setDisplayFormat("yyyy-MM-dd")
        grid.addWidget(self.dt_tanggal, 0, 1)

        # 2. Jumlah Liter Solar
        grid.addWidget(QLabel("Jumlah Solar (Liter):*"), 1, 0, Qt.AlignVCenter)
        self.spin_liter = QDoubleSpinBox()
        self.spin_liter.setRange(0.1, 50000.0)
        self.spin_liter.setDecimals(1)
        self.spin_liter.setValue(50.0)
        self.spin_liter.setSuffix(" Liter")
        self.spin_liter.setGroupSeparatorShown(True)
        grid.addWidget(self.spin_liter, 1, 1)

        # 3. Keperluan / Buat Apa (Keterangan)
        grid.addWidget(QLabel("Keperluan / Buat Apa:*"), 2, 0, Qt.AlignVCenter)
        self.txt_keterangan = QLineEdit()
        self.txt_keterangan.setPlaceholderText("Contoh: Genset Plant, Truk Mixer DT-01, Loader, dll")
        grid.addWidget(self.txt_keterangan, 2, 1)

        self.content_layout.addWidget(frame)

        # Info Banner
        lbl_info = QLabel(
            "💡 <b>Otomatisasi:</b> Pengeluaran solar ini akan langsung <b>memotong stok fisik material Solar</b> di tangki/gudang tanpa mencatat di kas kantor (karena pembelian/piutang solar sudah dicatat saat stok masuk)."
        )
        lbl_info.setStyleSheet(f"""
            background-color: {styles.COLOR_INFO_BG};
            color: {styles.COLOR_INFO};
            border: 1px solid #BAE6FD;
            border-radius: 6px;
            padding: 8px 12px;
            font-size: 11.5px;
        """)
        lbl_info.setWordWrap(True)
        self.content_layout.addWidget(lbl_info)

        self.btn_save.setText("💾 Simpan Pengeluaran Solar")
        self.btn_save.clicked.connect(self.save)
        self.btn_cancel.setText("Batal")
        self.btn_cancel.clicked.connect(self.reject)

    def save(self):
        tgl = self.dt_tanggal.date().toString("yyyy-MM-dd")
        lit = self.spin_liter.value()
        ket = self.txt_keterangan.text().strip()

        if lit <= 0:
            QMessageBox.warning(self, "Peringatan", "Jumlah pengeluaran Solar harus lebih besar dari 0 Liter!")
            return

        if not ket:
            ket = "Operasional Plant / Armada"

        parent_view = self.parent()
        uid = parent_view.current_user_id if (parent_view and hasattr(parent_view, "current_user_id")) else None

        ok, msg, kas_id = produksi_service.catat_pengeluaran_bbm_keseluruhan(
            tanggal=tgl,
            liter=lit,
            keterangan=ket,
            user_id=uid
        )
        if ok:
            QMessageBox.information(self, "Berhasil Disimpan", msg)
            self.accept()
        else:
            QMessageBox.critical(self, "Gagal", msg)


# ==========================================
# DIALOG EDIT TRIP PENGIRIMAN
# ==========================================
class EditPengirimanTripDialog(ModernDialog):
    def __init__(self, trip_data: dict, parent=None):
        sj = trip_data.get("no_surat_jalan") or f"Trip #{trip_data.get('id')}"
        super().__init__(f"Edit Data Pengiriman Trip: {sj}", parent, min_width=520)
        self.trip_data = trip_data
        self.mutu_list = mutu_beton_service.get_all()
        self.init_ui()

    def init_ui(self):
        info_lbl = QLabel(
            "Perbaiki data pengiriman jika terjadi kesalahan input. "
            "Stok material fisik dan akumulasi sisa volume invoice akan disesuaikan secara otomatis."
        )
        info_lbl.setStyleSheet(f"color: {styles.COLOR_TEXT_MUTED}; font-size: 12px; margin-bottom: 6px;")
        info_lbl.setWordWrap(True)
        self.content_layout.addWidget(info_lbl)

        grid = QGridLayout()
        grid.setVerticalSpacing(10)
        grid.setHorizontalSpacing(12)

        # Tanggal
        grid.addWidget(QLabel("Tanggal Pengiriman:*"), 0, 0)
        self.dt_tgl = QDateEdit()
        self.dt_tgl.setCalendarPopup(True)
        self.dt_tgl.setDisplayFormat("yyyy-MM-dd")
        tgl_str = self.trip_data.get("tanggal") or ""
        q_date = QDate.fromString(tgl_str, "yyyy-MM-dd") if tgl_str else QDate.currentDate()
        self.dt_tgl.setDate(q_date if q_date.isValid() else QDate.currentDate())
        grid.addWidget(self.dt_tgl, 0, 1)

        # No Surat Jalan
        grid.addWidget(QLabel("No Surat Jalan:*"), 1, 0)
        self.txt_sj = QLineEdit(str(self.trip_data.get("no_surat_jalan") or ""))
        grid.addWidget(self.txt_sj, 1, 1)

        # Mutu Beton
        grid.addWidget(QLabel("Mutu Beton:*"), 2, 0)
        self.cb_mutu = QComboBox()
        self.cb_mutu.setView(QListView())
        cur_mutu_id = self.trip_data.get("mutu_beton_id")
        cur_idx = 0
        for idx, m in enumerate(self.mutu_list):
            self.cb_mutu.addItem(f"{m['kode']} ({m['nama']})", m["id"])
            if m["id"] == cur_mutu_id or m["kode"] == self.trip_data.get("mutu_kode"):
                cur_idx = idx
        self.cb_mutu.setCurrentIndex(cur_idx)
        grid.addWidget(self.cb_mutu, 2, 1)

        # Volume (m3)
        grid.addWidget(QLabel("Volume Kirim (m³):*"), 3, 0)
        self.spn_vol = QDoubleSpinBox()
        self.spn_vol.setRange(0.1, 1000.0)
        self.spn_vol.setDecimals(2)
        self.spn_vol.setSuffix(" m³")
        self.spn_vol.setValue(float(self.trip_data.get("volume_m3") or 0))
        grid.addWidget(self.spn_vol, 3, 1)

        # Armada Truk Mixer
        grid.addWidget(QLabel("Armada Truk Mixer:"), 4, 0)
        self.txt_plat = QLineEdit(str(self.trip_data.get("no_plat_truk") or ""))
        grid.addWidget(self.txt_plat, 4, 1)

        # Driver
        grid.addWidget(QLabel("Driver / Sopir:"), 5, 0)
        self.txt_driver = QLineEdit(str(self.trip_data.get("driver") or ""))
        grid.addWidget(self.txt_driver, 5, 1)

        # Catatan
        grid.addWidget(QLabel("Catatan:"), 6, 0)
        self.txt_catatan = QLineEdit(str(self.trip_data.get("catatan") or ""))
        grid.addWidget(self.txt_catatan, 6, 1)

        self.content_layout.addLayout(grid)

        self.btn_save.setText("💾 Simpan Perubahan")
        self.btn_save.clicked.connect(self.on_save)

    def on_save(self):
        tgl = self.dt_tgl.date().toString("yyyy-MM-dd")
        sj = self.txt_sj.text().strip()
        mutu_id = self.cb_mutu.currentData()
        vol = self.spn_vol.value()
        plat = self.txt_plat.text().strip()
        driver = self.txt_driver.text().strip()
        catatan = self.txt_catatan.text().strip()

        if not sj:
            QMessageBox.warning(self, "Peringatan", "No Surat Jalan tidak boleh kosong!")
            return

        if vol <= 0:
            QMessageBox.warning(self, "Peringatan", "Volume kirim harus lebih dari 0!")
            return

        ok, msg = produksi_service.update_pengiriman_trip(
            pengiriman_id=self.trip_data["id"],
            tanggal=tgl,
            no_surat_jalan=sj,
            mutu_beton_id=mutu_id,
            volume_m3=vol,
            no_plat_truk=plat,
            driver=driver,
            catatan=catatan
        )

        if ok:
            QMessageBox.information(self, "Sukses", msg)
            self.accept()
        else:
            QMessageBox.warning(self, "Gagal", msg)


# ==========================================
# 2b. DIALOG EDIT TOTAL VOLUME INVOICE (OVER VOLUME)
# ==========================================
class EditVolumeInvoiceDialog(ModernDialog):
    """
    Dialog popup modern untuk mengubah Total Volume Kontrak / Invoice Proyek.
    Sangat berguna jika terjadi over volume pengecoran di lapangan (realisasi > estimasi),
    atau jika volume kontrak perlu disesuaikan dengan kebutuhan riil proyek.
    """
    def __init__(self, data: dict, parent=None):
        p_nama = data.get("proyek_nama") or "Proyek"
        super().__init__(f"Edit Total Volume Invoice: {p_nama}", parent, min_width=520)
        self.data = data
        self.init_ui()

    def init_ui(self):
        # Penjelasan Banner
        info_lbl = QLabel(
            "<b>Penyesuaian Volume Invoice (Over Volume / Koreksi Kontrak):</b><br>"
            "Jika volume pengecoran di lapangan bertambah (over-volume) atau terjadi perubahan kontrak, "
            "sesuaikan volume invoice di sini. Sisa volume kirim, status proyek, dan nilai piutang tagihan "
            "akan disinkronkan secara otomatis."
        )
        info_lbl.setStyleSheet("""
            QLabel {
                background-color: #F0FDF4;
                color: #166534;
                border: 1px solid #BBF7D0;
                border-radius: 6px;
                padding: 8px 10px;
                font-size: 11.5px;
            }
        """)
        info_lbl.setWordWrap(True)
        self.content_layout.addWidget(info_lbl)

        # Card Rincian Saat Ini
        stat_frame = QFrame()
        stat_frame.setStyleSheet("""
            QFrame {
                background-color: #F8FAFC;
                border: 1px solid #CBD5E1;
                border-radius: 6px;
                padding: 10px 12px;
            }
        """)
        s_grid = QGridLayout(stat_frame)
        s_grid.setVerticalSpacing(6)
        s_grid.setHorizontalSpacing(12)

        p_nama = self.data.get("proyek_nama") or "-"
        no_inv = self.data.get("no_invoice") or "-"
        self.vol_inv_lama = float(self.data.get("total_volume_invoice") or self.data.get("total_volume_awal") or 0.0)
        self.vol_kirim_saat_ini = float(self.data.get("total_sudah_dikirim") or self.data.get("total_volume_terkirim") or 0.0)
        jml_kirim = int(self.data.get("jumlah_pengiriman") or self.data.get("jumlah_trip") or 0)

        s_grid.addWidget(QLabel("Nama Proyek:"), 0, 0)
        s_grid.addWidget(QLabel(f"<b>{p_nama}</b>"), 0, 1)

        s_grid.addWidget(QLabel("No. Invoice:"), 1, 0)
        lbl_inv_show = QLabel(f"<b>{no_inv}</b>")
        if no_inv == "-":
            lbl_inv_show.setText("<b style='color: #64748B;'>- (Akan dibuat otomatis)</b>")
        s_grid.addWidget(lbl_inv_show, 1, 1)

        s_grid.addWidget(QLabel("Total Sudah Dikirim:"), 2, 0)
        lbl_dikirim = QLabel(f"<b style='color: #059669;'>{styles.format_number(self.vol_kirim_saat_ini, 2)} m³</b> ({jml_kirim} kali trip)")
        s_grid.addWidget(lbl_dikirim, 2, 1)

        s_grid.addWidget(QLabel("Volume Invoice Saat Ini:"), 3, 0)
        lbl_lama = QLabel(f"<b style='color: #1E3A8A;'>{styles.format_number(self.vol_inv_lama, 2)} m³</b>")
        s_grid.addWidget(lbl_lama, 3, 1)

        self.content_layout.addWidget(stat_frame)
        self.content_layout.addSpacing(4)

        # Form Input Volume Baru
        form_grid = QGridLayout()
        form_grid.setVerticalSpacing(10)
        form_grid.setHorizontalSpacing(12)

        form_grid.addWidget(QLabel("<b>Total Volume Invoice Baru (m³):*</b>"), 0, 0)
        self.spn_vol = QDoubleSpinBox()
        self.spn_vol.setRange(0.01, 99999.00)
        self.spn_vol.setDecimals(2)
        self.spn_vol.setSuffix(" m³")
        self.spn_vol.setFixedHeight(34)
        self.spn_vol.setStyleSheet("font-size: 13px; font-weight: 700; color: #1E3A8A;")

        # Nilai awal
        initial_vol = max(self.vol_inv_lama, self.vol_kirim_saat_ini)
        if initial_vol <= 0:
            initial_vol = 1.0
        self.spn_vol.setValue(initial_vol)
        self.spn_vol.valueChanged.connect(self.on_volume_changed)
        form_grid.addWidget(self.spn_vol, 0, 1)

        form_grid.addWidget(QLabel("Alasan / Keterangan Penyesuaian:"), 1, 0)
        self.txt_keterangan = QLineEdit()
        self.txt_keterangan.setPlaceholderText("Contoh: Penyesuaian over-volume pengecoran lapangan")
        self.txt_keterangan.setText("Penyesuaian over-volume pengecoran")
        form_grid.addWidget(self.txt_keterangan, 1, 1)

        self.content_layout.addLayout(form_grid)

        # Preview Live Box
        self.box_preview = QFrame()
        self.box_preview.setStyleSheet("""
            QFrame {
                background-color: #EFF6FF;
                border: 1.5px dashed #93C5FD;
                border-radius: 6px;
                padding: 10px 12px;
            }
        """)
        prev_lay = QVBoxLayout(self.box_preview)
        prev_lay.setSpacing(4)

        self.lbl_prev_selisih = QLabel()
        self.lbl_prev_sisa = QLabel()
        self.lbl_prev_status = QLabel()

        prev_lay.addWidget(self.lbl_prev_selisih)
        prev_lay.addWidget(self.lbl_prev_sisa)
        prev_lay.addWidget(self.lbl_prev_status)
        self.content_layout.addWidget(self.box_preview)

        self.btn_save.setText("💾 Simpan Perubahan Volume")
        self.btn_save.clicked.connect(self.on_save)

        self.on_volume_changed(self.spn_vol.value())

    def on_volume_changed(self, new_val: float):
        diff = new_val - self.vol_inv_lama
        sisa = max(0.0, new_val - self.vol_kirim_saat_ini)

        if diff > 0.001:
            diff_text = f"<b style='color: #2563EB;'>Over Volume (+{styles.format_number(diff, 2)} m³)</b> dibanding kontrak awal"
        elif diff < -0.001:
            diff_text = f"<b style='color: #D97706;'>Pengurangan ({styles.format_number(diff, 2)} m³)</b> dibanding kontrak awal"
        else:
            diff_text = "<b>Volume sama dengan kontrak saat ini</b>"

        sisa_color = "#15803D" if sisa <= 0.001 else "#DC2626"
        sisa_text = f"Sisa Pengiriman Baru: <b style='color: {sisa_color};'>{styles.format_number(sisa, 2)} m³</b>"
        
        status_text = "Status Proyek Baru: <b style='color: #059669;'>✅ Selesai</b> (Semua volume terpenuhi)" if sisa <= 0.001 else f"Status Proyek Baru: <b style='color: #2563EB;'>⏳ Berjalan</b> (Masih sisa {styles.format_number(sisa, 2)} m³ untuk dikirim)"

        self.lbl_prev_selisih.setText(f"• Penyesuaian: {diff_text}")
        self.lbl_prev_sisa.setText(f"• {sisa_text}")
        self.lbl_prev_status.setText(f"• {status_text}")

    def on_save(self):
        new_vol = self.spn_vol.value()
        if new_vol <= 0:
            QMessageBox.warning(self, "Peringatan", "Volume baru harus lebih besar dari 0 m³!")
            return

        if new_vol < self.vol_kirim_saat_ini:
            confirm = QMessageBox.question(
                self,
                "Konfirmasi Volume Lebih Kecil",
                f"Volume baru ({styles.format_number(new_vol, 2)} m³) lebih kecil dari total yang sudah dikirim ({styles.format_number(self.vol_kirim_saat_ini, 2)} m³).\n\nApakah Anda yakin ingin tetap menyimpan?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if confirm != QMessageBox.Yes:
                return

        ket = self.txt_keterangan.text().strip()
        pr_id = self.data.get("proyek_id")
        inv_id = self.data.get("invoice_id")

        ok, msg, result_id = invoice_service.update_total_volume_invoice(
            proyek_id=pr_id,
            invoice_id=inv_id,
            new_volume=new_vol,
            keterangan=ket
        )

        if ok:
            QMessageBox.information(self, "Sukses", msg)
            if result_id and "invoice_id" in self.data:
                self.data["invoice_id"] = result_id
            self.accept()
        else:
            QMessageBox.warning(self, "Gagal", msg)


# ==========================================
# 3. DIALOG RINCIAN PENGIRIMAN PROYEK (GROUP)
# ==========================================
class RincianKirimanProyekDialog(ModernDialog):
    """
    Dialog popup modern yang menampilkan seluruh histori & rincian pengiriman untuk 1 proyek.
    Menampilkan:
    - Proyek Tujuan & No. Invoice
    - Total Volume Invoice (m3) (Dapat Diedit untuk over-volume)
    - Total Sudah Dikirim (m3)
    - Sisa Pengiriman (m3)
    - Jumlah Pengiriman (Trip)
    - Status Proyek (Otomatis: 'Berjalan' jika sisa > 0, 'Selesai' jika sisa = 0)
    - Tabel Daftar Setiap Pengiriman Trip & Aksi Edit / Cetak Surat Jalan
    """
    def __init__(self, row_data: dict, parent=None):
        proyek_nama = row_data.get("proyek_nama") or "Proyek"
        super().__init__(f"Rincian Pengiriman Proyek: {proyek_nama}", parent, min_width=860)
        self.row_data = row_data
        self.detail_data = {}
        self.init_rincian()

    def init_rincian(self):
        # Header Cards / Summary Frame
        self.head_frame = QFrame()
        self.head_frame.setStyleSheet("""
            QFrame {
                background-color: #F8FAFC;
                border: 1.5px solid #CBD5E1;
                border-radius: 8px;
                padding: 12px 14px;
            }
        """)
        self.h_grid = QGridLayout(self.head_frame)
        self.h_grid.setVerticalSpacing(8)
        self.h_grid.setHorizontalSpacing(16)

        # Widgets
        self.lbl_p_nama = QLabel("<b>-</b>")
        self.lbl_no_inv = QLabel("<b>-</b>")
        
        # Container Volume Invoice dengan Tombol Edit Over-Volume
        vol_inv_box = QWidget()
        vol_inv_lay = QHBoxLayout(vol_inv_box)
        vol_inv_lay.setContentsMargins(0, 0, 0, 0)
        vol_inv_lay.setSpacing(8)

        self.lbl_vol_inv = QLabel("<b>0.00 m³</b>")
        
        self.btn_edit_vol = QPushButton("✏️ Edit")
        self.btn_edit_vol.setCursor(Qt.PointingHandCursor)
        self.btn_edit_vol.setFixedHeight(22)
        self.btn_edit_vol.setStyleSheet("""
            QPushButton {
                background-color: #EFF6FF;
                color: #2563EB;
                border: 1px solid #BFDBFE;
                border-radius: 4px;
                padding: 1px 7px;
                font-size: 11px;
                font-weight: 700;
            }
            QPushButton:hover {
                background-color: #DBEAFE;
                color: #1D4ED8;
                border-color: #93C5FD;
            }
        """)
        self.btn_edit_vol.setToolTip("Edit Total Volume Invoice (Penyesuaian Over Volume / Kontrak)")
        self.btn_edit_vol.clicked.connect(self.on_edit_total_volume)

        vol_inv_lay.addWidget(self.lbl_vol_inv)
        vol_inv_lay.addWidget(self.btn_edit_vol)
        vol_inv_lay.addStretch()

        self.lbl_vol_kirim = QLabel("<b>0.00 m³</b>")
        self.lbl_sisa_vol = QLabel("<b>0.00 m³</b>")
        self.lbl_status = QLabel("<b>-</b>")

        # Row 0
        self.h_grid.addWidget(QLabel("Nama Proyek:"), 0, 0)
        self.h_grid.addWidget(self.lbl_p_nama, 0, 1)
        self.h_grid.addWidget(QLabel("No. Invoice:"), 0, 2)
        self.h_grid.addWidget(self.lbl_no_inv, 0, 3)

        # Row 1
        self.h_grid.addWidget(QLabel("Total Volume Invoice:"), 1, 0)
        self.h_grid.addWidget(vol_inv_box, 1, 1)
        self.h_grid.addWidget(QLabel("Total Sudah Dikirim:"), 1, 2)
        self.h_grid.addWidget(self.lbl_vol_kirim, 1, 3)

        # Row 2
        self.h_grid.addWidget(QLabel("Sisa Pengiriman:"), 2, 0)
        self.h_grid.addWidget(self.lbl_sisa_vol, 2, 1)
        self.h_grid.addWidget(QLabel("Status Proyek:"), 2, 2)
        self.h_grid.addWidget(self.lbl_status, 2, 3)

        self.content_layout.addWidget(self.head_frame)
        self.content_layout.addSpacing(6)

        # Section Table
        lbl_tbl = QLabel("DAFTAR SELURUH PENGIRIMAN BETON COR UNTUK PROYEK INI:")
        lbl_tbl.setStyleSheet(f"font-weight: 700; color: {styles.COLOR_PRIMARY_DARK}; font-size: 12px;")
        self.content_layout.addWidget(lbl_tbl)

        self.table_kiriman = ModernTableWidget([
            "Trip", "Tanggal", "No Surat Jalan", "Mutu", "Volume (m³)", "Armada Mixer", "Driver", "Aksi"
        ])
        self.table_kiriman.setColumnWidth(0, 45)
        self.table_kiriman.setColumnWidth(1, 90)
        self.table_kiriman.setColumnWidth(2, 140)
        self.table_kiriman.setColumnWidth(3, 75)
        self.table_kiriman.setColumnWidth(4, 85)
        self.table_kiriman.setColumnWidth(5, 115)
        self.table_kiriman.setColumnWidth(6, 100)
        self.table_kiriman.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table_kiriman.setColumnWidth(7, 145)

        self.content_layout.addWidget(self.table_kiriman)

        # Footer Action Buttons
        foot_lay = QHBoxLayout()
        foot_lay.setSpacing(10)

        self.btn_dlg_inv = PrimaryButton("📄 Cetak Invoice (PDF)")
        self.btn_dlg_inv.setFixedHeight(34)
        self.btn_dlg_inv.clicked.connect(self.on_cetak_inv)
        foot_lay.addWidget(self.btn_dlg_inv)
        foot_lay.addStretch()

        self.content_layout.addLayout(foot_lay)

        self.btn_save.setVisible(False)
        self.btn_cancel.setText("Tutup")

        self.refresh_popup_data()

    def refresh_popup_data(self):
        pr_id = self.row_data.get("proyek_id")
        inv_id = self.row_data.get("invoice_id")
        p_id = self.row_data.get("id")

        self.detail_data = invoice_service.get_rincian_kiriman_proyek_detail(proyek_id=pr_id, invoice_id=inv_id, pengiriman_id=p_id)
        detail = self.detail_data

        if detail.get("invoice_id"):
            self.row_data["invoice_id"] = detail.get("invoice_id")

        p_nama = detail.get("proyek_nama") or "-"
        no_inv = detail.get("no_invoice") or "-"
        vol_inv = float(detail.get("total_volume_invoice") or 0)
        vol_kirim = float(detail.get("total_sudah_dikirim") or 0)
        sisa_vol = float(detail.get("sisa_pengiriman") or 0)
        jml_kirim = int(detail.get("jumlah_pengiriman") or 0)
        status_str = detail.get("status") or "Berjalan"

        self.lbl_p_nama.setText(f"<b>{p_nama}</b>")
        self.lbl_no_inv.setText(f"<b>{no_inv}</b>")
        self.lbl_vol_inv.setText(f"<b style='font-size: 13px; color: #1E3A8A;'>{styles.format_number(vol_inv, 2)} m³</b>")
        self.lbl_vol_kirim.setText(f"<b style='font-size: 13px; color: #059669;'>{styles.format_number(vol_kirim, 2)} m³</b>")
        
        sisa_color = "#15803D" if sisa_vol <= 0.001 else "#DC2626"
        self.lbl_sisa_vol.setText(f"<b style='font-size: 13px; color: {sisa_color};'>{styles.format_number(sisa_vol, 2)} m³</b>")

        st_badge = "✅ Selesai" if status_str.lower() == "selesai" or sisa_vol <= 0.001 else "⏳ Berjalan"
        st_color = "#059669" if status_str.lower() == "selesai" or sisa_vol <= 0.001 else "#2563EB"
        self.lbl_status.setText(f"<b style='color: {st_color};'>{st_badge}</b> ({jml_kirim} kali pengiriman)")

        kiriman_list = detail.get("kiriman_list") or []
        self.table_kiriman.setRowCount(len(kiriman_list))

        for idx, k in enumerate(kiriman_list, start=1):
            trip_item = QTableWidgetItem(f"#{idx}")
            trip_item.setTextAlignment(Qt.AlignCenter)
            self.table_kiriman.setItem(idx - 1, 0, trip_item)

            self.table_kiriman.setItem(idx - 1, 1, QTableWidgetItem(str(k.get("tanggal") or "-")))
            self.table_kiriman.setItem(idx - 1, 2, QTableWidgetItem(str(k.get("no_surat_jalan") or "-")))
            
            m_item = QTableWidgetItem(str(k.get("mutu_kode") or "-"))
            m_item.setTextAlignment(Qt.AlignCenter)
            self.table_kiriman.setItem(idx - 1, 3, m_item)

            v_item = QTableWidgetItem(f"{styles.format_number(k.get('volume_m3') or 0, 2)} m³")
            v_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table_kiriman.setItem(idx - 1, 4, v_item)

            plat = k.get("no_plat_truk") or "-"
            self.table_kiriman.setItem(idx - 1, 5, QTableWidgetItem(plat))
            self.table_kiriman.setItem(idx - 1, 6, QTableWidgetItem(str(k.get("driver") or "-")))

            act_w = QWidget()
            act_lay = QHBoxLayout(act_w)
            act_lay.setContentsMargins(2, 2, 2, 2)
            act_lay.setSpacing(4)
            act_lay.setAlignment(Qt.AlignCenter)

            # Tombol Edit Trip
            btn_edit = QPushButton("✏️ Edit")
            btn_edit.setCursor(Qt.PointingHandCursor)
            btn_edit.setFixedHeight(24)
            btn_edit.setStyleSheet("""
                QPushButton {
                    background-color: #EFF6FF;
                    color: #2563EB;
                    border: 1px solid #BFDBFE;
                    border-radius: 4px;
                    padding: 2px 6px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #DBEAFE;
                    color: #1D4ED8;
                }
            """)
            btn_edit.setToolTip("Koreksi data tanggal, no surat jalan, mutu, volume, truk mixer, driver")
            btn_edit.clicked.connect(lambda _, trip_item=k: self.on_edit_trip(trip_item))
            act_lay.addWidget(btn_edit)

            # Tombol Cetak SJ
            btn_sj = QPushButton("📄 Cetak SJ")
            btn_sj.setCursor(Qt.PointingHandCursor)
            btn_sj.setFixedHeight(24)
            btn_sj.setStyleSheet("""
                QPushButton {
                    background-color: #F0FDF4;
                    color: #16A34A;
                    border: 1px solid #86EFAC;
                    border-radius: 4px;
                    padding: 2px 6px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #DCFCE7;
                    color: #15803D;
                }
            """)
            btn_sj.clicked.connect(lambda _, kid=k["id"]: self.on_cetak_sj(kid))
            act_lay.addWidget(btn_sj)

            self.table_kiriman.setCellWidget(idx - 1, 7, act_w)

    def on_edit_total_volume(self):
        data_to_pass = dict(self.row_data)
        if self.detail_data:
            data_to_pass.update(self.detail_data)
        dlg = EditVolumeInvoiceDialog(data_to_pass, parent=self)
        if dlg.exec():
            if data_to_pass.get("invoice_id"):
                self.row_data["invoice_id"] = data_to_pass.get("invoice_id")
            self.refresh_popup_data()
            parent_obj = self.parent()
            if parent_obj and hasattr(parent_obj, "refresh_all"):
                parent_obj.refresh_all()
                if hasattr(parent_obj, "data_changed"):
                    parent_obj.data_changed.emit()

    def on_edit_trip(self, trip_item: dict):
        dlg = EditPengirimanTripDialog(trip_item, parent=self)
        if dlg.exec():
            self.refresh_popup_data()
            parent_obj = self.parent()
            if parent_obj and hasattr(parent_obj, "refresh_all"):
                parent_obj.refresh_all()
                if hasattr(parent_obj, "data_changed"):
                    parent_obj.data_changed.emit()

    def on_cetak_sj(self, pengiriman_id: int):
        parent_obj = self.parent()
        if parent_obj and hasattr(parent_obj, "lihat_surat_jalan"):
            parent_obj.lihat_surat_jalan(pengiriman_id)
        else:
            temp_dir = os.path.join(tempfile.gettempdir(), "akp_surat_jalan")
            os.makedirs(temp_dir, exist_ok=True)
            filepath = os.path.join(temp_dir, f"Surat_Jalan_{pengiriman_id}_{datetime.now().strftime('%H%M%S')}.pdf")
            ok, res = export_service.cetak_surat_jalan_pdf(filepath, pengiriman_id)
            if ok:
                export_service.open_pdf_document(filepath)

    def on_cetak_inv(self):
        inv_id = self.detail_data.get("invoice_id") or self.row_data.get("invoice_id")
        p_id = self.row_data.get("id")
        parent_obj = self.parent()
        if parent_obj and hasattr(parent_obj, "lihat_invoice"):
            parent_obj.lihat_invoice(pengiriman_id=p_id, invoice_id=inv_id)
        else:
            temp_dir = os.path.join(tempfile.gettempdir(), "akp_invoice")
            os.makedirs(temp_dir, exist_ok=True)
            filepath = os.path.join(temp_dir, f"Invoice_{inv_id or p_id}_{datetime.now().strftime('%H%M%S')}.pdf")
            ok, res = export_service.cetak_invoice_pdf(filepath, pengiriman_id=p_id, invoice_id=inv_id)
            if ok:
                export_service.open_pdf_document(filepath)



# ==========================================
# 4. DIALOG DETAIL PENGIRIMAN & MATERIAL
# ==========================================
class DetailPengirimanDialog(ModernDialog):
    def __init__(self, pengiriman_data, parent=None):
        title = f"Rincian Pengiriman & Pemakaian Material: {pengiriman_data.get('no_surat_jalan') or 'Pengiriman'}"
        super().__init__(title, parent, min_width=680)
        self.pengiriman_data = pengiriman_data
        self.init_details()

    def init_details(self):
        d = self.pengiriman_data
        
        info_lay = QGridLayout()
        info_lay.setSpacing(6)
        
        info_lay.addWidget(QLabel("No. Surat Jalan:"), 0, 0)
        info_lay.addWidget(QLabel(f"<b>{d.get('no_surat_jalan') or '-'}</b>"), 0, 1)

        info_lay.addWidget(QLabel("Tanggal Pengiriman:"), 0, 2)
        info_lay.addWidget(QLabel(f"<b>{d.get('tanggal')}</b>"), 0, 3)

        info_lay.addWidget(QLabel("Mutu Beton:"), 1, 0)
        info_lay.addWidget(QLabel(f"<b>{d.get('mutu_kode')}</b> ({d.get('mutu_nama') or '-'})"), 1, 1)

        info_lay.addWidget(QLabel("Volume Cor:"), 1, 2)
        info_lay.addWidget(QLabel(f"<b>{styles.format_number(d.get('volume_m3'), 2)} m³</b>"), 1, 3)

        info_lay.addWidget(QLabel("Proyek Tujuan:"), 2, 0)
        info_lay.addWidget(QLabel(f"<b>{d.get('proyek_nama')}</b>"), 2, 1)

        info_lay.addWidget(QLabel("Lokasi / Segmen:"), 2, 2)
        info_lay.addWidget(QLabel(f"<b>{d.get('tujuan_pengiriman') or '-'}</b>"), 2, 3)

        info_lay.addWidget(QLabel("Truk Mixer & Driver:"), 3, 0)
        info_lay.addWidget(QLabel(f"{d.get('no_plat_truk') or '-'} / {d.get('driver') or '-'}"), 3, 1)

        no_inv = d.get('no_invoice') or "-"
        info_lay.addWidget(QLabel("No. Invoice Kontrak:"), 3, 2)
        info_lay.addWidget(QLabel(f"<b>{no_inv}</b>"), 3, 3)

        info_lay.addWidget(QLabel("Catatan:"), 4, 0)
        info_lay.addWidget(QLabel(f"{d.get('catatan') or '-'}"), 4, 1, 1, 3)

        self.content_layout.addLayout(info_lay)
        self.content_layout.addWidget(QFrame(frameShape=QFrame.HLine))

        # Financial Snapshot (POS / Cashier Integration)
        lbl_fin = QLabel("RINGKASAN KEUANGAN & MARGIN LABA (POS SNAPSHOT):")
        lbl_fin.setStyleSheet(f"font-weight: 700; color: {styles.COLOR_PRIMARY_DARK}; font-size: 12px;")
        self.content_layout.addWidget(lbl_fin)

        fin_grid = QGridLayout()
        fin_grid.setSpacing(8)

        hpp_m3 = float(d.get("hpp_per_m3") or 0)
        tot_hpp = float(d.get("total_hpp") or 0)
        h_jual_m3 = float(d.get("harga_jual_per_m3") or 0)
        tot_pend = float(d.get("total_pendapatan") or 0)
        margin_rp = float(d.get("margin_laba_rp") or 0)
        margin_pct = float(d.get("margin_laba_persen") or 0)

        c1 = StatCard("HPP per m³", styles.format_rupiah(hpp_m3), f"Total HPP: {styles.format_rupiah(tot_hpp)}", "#64748B")
        c2 = StatCard("Harga Jual / m³", styles.format_rupiah(h_jual_m3), f"Total Invoice: {styles.format_rupiah(tot_pend)}", "#2563EB")
        c3 = StatCard("Laba Kotor (Gross)", styles.format_rupiah(margin_rp), f"Margin: {margin_pct:.1f}%", "#059669" if margin_rp >= 0 else "#DC2626")
        
        fin_grid.addWidget(c1, 0, 0)
        fin_grid.addWidget(c2, 0, 1)
        fin_grid.addWidget(c3, 0, 2)
        self.content_layout.addLayout(fin_grid)
        self.content_layout.addWidget(QFrame(frameShape=QFrame.HLine))

        # Rincian Material Terpakai
        lbl_tbl = QLabel("RINCIAN PEMAKAIAN MATERIAL YANG DIPOTONG DARI STOK:")
        lbl_tbl.setStyleSheet(f"font-weight: 700; color: {styles.COLOR_PRIMARY_DARK}; font-size: 12px;")
        self.content_layout.addWidget(lbl_tbl)

        self.table_details = ModernTableWidget(["Kode Material", "Nama Material", "Jumlah Terpakai", "Satuan"])
        self.table_details.setColumnWidth(0, 110)
        self.table_details.setColumnWidth(1, 200)
        self.table_details.setColumnWidth(2, 140)
        self.table_details.setColumnWidth(3, 80)
        self.content_layout.addWidget(self.table_details)

        details = produksi_service.get_pengiriman_detail_by_id(d["id"])
        self.table_details.setRowCount(len(details))
        for idx, item in enumerate(details):
            self.table_details.setItem(idx, 0, QTableWidgetItem(str(item["material_kode"])))
            self.table_details.setItem(idx, 1, QTableWidgetItem(str(item["material_nama"])))
            
            qty_item = QTableWidgetItem(f"{styles.format_number(item['jumlah_terpakai'], 2)}")
            qty_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.table_details.setItem(idx, 2, qty_item)

            self.table_details.setItem(idx, 3, QTableWidgetItem(str(item["material_satuan"])))

        # Tombol aksi cetak dokumen di bagian footer
        btn_print_lay = QHBoxLayout()
        btn_print_lay.setSpacing(10)

        self.btn_dlg_inv = PrimaryButton("📄 Cetak Invoice (PDF)")
        self.btn_dlg_inv.setFixedHeight(34)
        self.btn_dlg_inv.clicked.connect(self.on_print_invoice)

        self.btn_dlg_sj = SuccessButton("📋 Cetak Surat Jalan (PDF)")
        self.btn_dlg_sj.setFixedHeight(34)
        self.btn_dlg_sj.clicked.connect(self.on_print_sj)

        btn_print_lay.addWidget(self.btn_dlg_inv)
        btn_print_lay.addWidget(self.btn_dlg_sj)
        btn_print_lay.addStretch()

        self.content_layout.addLayout(btn_print_lay)

        self.btn_save.setVisible(False)
        self.btn_cancel.setText("Tutup")

    def on_print_invoice(self):
        parent_obj = self.parent()
        if parent_obj and hasattr(parent_obj, "lihat_invoice"):
            parent_obj.lihat_invoice(self.pengiriman_data["id"])

    def on_print_sj(self):
        parent_obj = self.parent()
        if parent_obj and hasattr(parent_obj, "lihat_surat_jalan"):
            parent_obj.lihat_surat_jalan(self.pengiriman_data["id"])


# ==========================================
# 5. MAIN PRODUKSI & PENGIRIMAN VIEW
# ==========================================
class ProduksiView(QWidget):
    data_changed = Signal()

    def __init__(self, user_session: dict = None, parent=None):
        super().__init__(parent)
        self.user_session = user_session or {}
        self.mutu_list = []
        self.proyek_list = []
        self.active_invoices = []
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self._do_calculate_live_preview)
        self.init_ui()

    @property
    def current_user_id(self) -> int:
        """Selalu baca user_id dari session terbaru (dinamis, bukan cached)"""
        uid = self.user_session.get("id")
        return int(uid) if uid else 1

    def init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 14, 16, 16)
        main_layout.setSpacing(12)

        self.tabs = QTabWidget()
        self.tab_input = QWidget()
        self.tab_riwayat = QWidget()

        self.setup_tab_input()
        self.setup_tab_riwayat()

        self.tabs.addTab(self.tab_input, "Produksi Kirim / Dispatch (POS)")
        self.tabs.addTab(self.tab_riwayat, "Riwayat Pengiriman Beton")

        main_layout.addWidget(self.tabs)
        self.refresh_all()

    # ------------------------------------------
    # TAB 1: FORM INPUT PRODUKSI KIRIM
    # ------------------------------------------
    def setup_tab_input(self):
        tab_layout = QVBoxLayout(self.tab_input)
        tab_layout.setContentsMargins(0, 0, 0, 0)
        tab_layout.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        content_widget = QWidget()
        content_widget.setObjectName("produksi_scroll_content")
        content_widget.setStyleSheet("#produksi_scroll_content { background: transparent; }")
        layout = QHBoxLayout(content_widget)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(16)
        layout.setAlignment(Qt.AlignTop)

        # Left: Form Frame
        form_frame = QFrame()
        form_frame.setProperty("class", "CardWidget")
        form_frame.setMinimumWidth(460)
        form_frame.setMaximumWidth(540)
        form_layout = QVBoxLayout(form_frame)
        form_layout.setContentsMargins(18, 18, 18, 18)
        form_layout.setSpacing(12)

        lbl_f_title = QLabel("DATA PRODUKSI & PENGIRIMAN BETON COR")
        lbl_f_title.setStyleSheet(f"font-weight: 700; color: {styles.COLOR_PRIMARY_DARK}; font-size: 13px;")
        form_layout.addWidget(lbl_f_title)

        # Grid Form Produksi Kirim
        grid = QGridLayout()
        grid.setVerticalSpacing(12)
        grid.setHorizontalSpacing(12)
        grid.setContentsMargins(0, 4, 0, 4)
        grid.setColumnMinimumWidth(0, 140)

        # 1. Tanggal Pengiriman
        grid.addWidget(QLabel("Tanggal Kirim:*"), 0, 0, Qt.AlignVCenter)
        self.dt_tanggal = QDateEdit()
        self.dt_tanggal.setCalendarPopup(True)
        self.dt_tanggal.setDate(QDate.currentDate())
        self.dt_tanggal.setDisplayFormat("yyyy-MM-dd")
        grid.addWidget(self.dt_tanggal, 0, 1)

        # 2. No Surat Jalan
        grid.addWidget(QLabel("No. Surat Jalan:"), 1, 0, Qt.AlignVCenter)
        self.txt_no_sj = QLineEdit()
        self.txt_no_sj.setPlaceholderText("Auto-generate (mis. SJ-20261003-001)")
        grid.addWidget(self.txt_no_sj, 1, 1)

        # 3. Proyek Tujuan (Satu Pintu Utama)
        lbl_proyek = QLabel("Proyek Tujuan:*")
        lbl_proyek.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        lbl_proyek.setContentsMargins(0, 6, 0, 0)
        grid.addWidget(lbl_proyek, 2, 0)

        proyek_container = QVBoxLayout()
        proyek_container.setSpacing(6)
        proyek_container.setContentsMargins(0, 0, 0, 0)

        self.cb_proyek = QComboBox()
        self.cb_proyek.setView(QListView())
        if self.cb_proyek.view():
            self.cb_proyek.view().setMinimumWidth(380)
        self.cb_proyek.setEditable(True)
        self.cb_proyek.setInsertPolicy(QComboBox.NoInsert)
        if self.cb_proyek.lineEdit():
            self.cb_proyek.lineEdit().setPlaceholderText("Pilih atau ketik langsung nama proyek...")
        self.cb_proyek.currentIndexChanged.connect(self.on_proyek_selected)
        proyek_container.addWidget(self.cb_proyek)

        # Baris tombol aksi cepat di bawah dropdown proyek
        btn_proyek_layout = QHBoxLayout()
        btn_proyek_layout.setSpacing(8)
        btn_proyek_layout.setContentsMargins(0, 0, 0, 0)

        btn_tambah_proyek = SecondaryButton("+ Proyek")
        btn_tambah_proyek.setToolTip("Tambah proyek baru ke master data")
        btn_tambah_proyek.clicked.connect(self.quick_add_proyek)
        btn_proyek_layout.addWidget(btn_tambah_proyek)

        self.btn_buat_invoice = SuccessButton("+ Invoice")
        self.btn_buat_invoice.setToolTip("Buat Invoice baru untuk proyek ini")
        self.btn_buat_invoice.clicked.connect(self.buka_form_buat_invoice)
        btn_proyek_layout.addWidget(self.btn_buat_invoice)
        btn_proyek_layout.addStretch()

        proyek_container.addLayout(btn_proyek_layout)
        grid.addLayout(proyek_container, 2, 1)

        # 4. Status Kontrak Terintegrasi Cerdas (Murni Banner Teks Informatif)
        self.frame_inv_status = QFrame()
        self.frame_inv_status.setStyleSheet("""
            QFrame {
                background-color: #EFF6FF;
                border: 1.5px solid #93C5FD;
                border-radius: 6px;
                padding: 6px 10px;
            }
        """)
        self.frame_inv_status.setVisible(False)
        inv_st_lay = QVBoxLayout(self.frame_inv_status)
        inv_st_lay.setContentsMargins(8, 6, 8, 6)
        inv_st_lay.setSpacing(4)

        self.lbl_inv_status_desc = QLabel()
        self.lbl_inv_status_desc.setWordWrap(True)
        self.lbl_inv_status_desc.setStyleSheet("color: #1E3A8A; font-size: 11px; background: transparent; border: none;")
        inv_st_lay.addWidget(self.lbl_inv_status_desc)

        grid.addWidget(self.frame_inv_status, 3, 1)

        # 5. Mutu Beton
        grid.addWidget(QLabel("Mutu Beton:*"), 4, 0, Qt.AlignVCenter)
        self.cb_mutu = QComboBox()
        self.cb_mutu.setView(QListView())
        self.cb_mutu.currentIndexChanged.connect(self.on_mutu_selected)
        grid.addWidget(self.cb_mutu, 4, 1)

        # 6. Volume Kirim Trip Ini (m3)
        grid.addWidget(QLabel("Volume Kirim Ini (m³):*"), 5, 0, Qt.AlignVCenter)
        self.spin_vol = QDoubleSpinBox()
        self.spin_vol.setRange(0.1, 1000.0)
        self.spin_vol.setDecimals(2)
        self.spin_vol.setValue(2.0)
        self.spin_vol.valueChanged.connect(self.calculate_live_preview)
        grid.addWidget(self.spin_vol, 5, 1)

        # 7. Harga Jual Satuan per m3
        grid.addWidget(QLabel("Harga Jual / m³ (Rp):*"), 6, 0, Qt.AlignVCenter)
        self.spin_harga_jual = QDoubleSpinBox()
        self.spin_harga_jual.setRange(0, 100_000_000)
        self.spin_harga_jual.setDecimals(0)
        self.spin_harga_jual.setSingleStep(10000)
        self.spin_harga_jual.setValue(850000)
        self.spin_harga_jual.setGroupSeparatorShown(True)
        self.spin_harga_jual.valueChanged.connect(self.calculate_live_preview)
        grid.addWidget(self.spin_harga_jual, 6, 1)

        # 8. Tipe Proyek (Luar / Dalam)
        grid.addWidget(QLabel("Tipe Proyek:"), 7, 0, Qt.AlignVCenter)
        tipe_btn_layout = QHBoxLayout()
        tipe_btn_layout.setSpacing(8)
        tipe_btn_layout.setContentsMargins(0, 0, 0, 0)

        self.btn_tipe_luar = QPushButton("🏗️ Proyek Luar")
        self.btn_tipe_luar.setCheckable(True)
        self.btn_tipe_luar.setChecked(True)
        self.btn_tipe_luar.setCursor(Qt.PointingHandCursor)
        self.btn_tipe_luar.setMinimumHeight(32)

        self.btn_tipe_dalam = QPushButton("🏭 Proyek Dalam")
        self.btn_tipe_dalam.setCheckable(True)
        self.btn_tipe_dalam.setCursor(Qt.PointingHandCursor)
        self.btn_tipe_dalam.setMinimumHeight(32)

        self.tipe_group = QButtonGroup(self)
        self.tipe_group.setExclusive(True)
        self.tipe_group.addButton(self.btn_tipe_luar, 0)
        self.tipe_group.addButton(self.btn_tipe_dalam, 1)

        style_luar = f"""
            QPushButton {{
                background-color: #F8FAFC;
                color: #475569;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 4px 8px;
                font-weight: 600;
                font-size: 11.5px;
            }}
            QPushButton:hover {{
                background-color: #EFF6FF;
                border-color: #93C5FD;
                color: #1D4ED8;
            }}
            QPushButton:checked {{
                background-color: {styles.COLOR_PRIMARY_LIGHT};
                color: #FFFFFF;
                border: 1.5px solid {styles.COLOR_PRIMARY_LIGHT};
                font-weight: 700;
            }}
        """
        style_dalam = f"""
            QPushButton {{
                background-color: #F8FAFC;
                color: #475569;
                border: 1.5px solid #CBD5E1;
                border-radius: 6px;
                padding: 4px 8px;
                font-weight: 600;
                font-size: 11.5px;
            }}
            QPushButton:hover {{
                background-color: #FFFBEB;
                border-color: #FDE68A;
                color: #B45309;
            }}
            QPushButton:checked {{
                background-color: #D97706;
                color: #FFFFFF;
                border: 1.5px solid #D97706;
                font-weight: 700;
            }}
        """
        self.btn_tipe_luar.setStyleSheet(style_luar)
        self.btn_tipe_dalam.setStyleSheet(style_dalam)

        tipe_btn_layout.addWidget(self.btn_tipe_luar, 1)
        tipe_btn_layout.addWidget(self.btn_tipe_dalam, 1)
        grid.addLayout(tipe_btn_layout, 7, 1)

        # 9. Detail Lokasi Pengiriman
        grid.addWidget(QLabel("Lokasi / Segment:"), 8, 0, Qt.AlignVCenter)
        self.txt_tujuan = QLineEdit()
        self.txt_tujuan.setPlaceholderText("Contoh: windusari / jembatan pier 1")
        grid.addWidget(self.txt_tujuan, 8, 1)

        # 10. Kendaraan / No Plat Truk Mixer
        grid.addWidget(QLabel("Kendaraan Mixer:*"), 9, 0, Qt.AlignVCenter)
        mixer_v_layout = QVBoxLayout()
        mixer_v_layout.setSpacing(4)

        mixer_layout = QHBoxLayout()
        mixer_layout.setSpacing(6)

        self.cb_plat_truk = QComboBox()
        self.cb_plat_truk.setView(QListView())
        self.cb_plat_truk.setEditable(True)
        self.cb_plat_truk.setInsertPolicy(QComboBox.NoInsert)
        if self.cb_plat_truk.lineEdit():
            self.cb_plat_truk.lineEdit().setPlaceholderText("Pilih armada mixer atau ketik plat...")
        self.cb_plat_truk.currentIndexChanged.connect(self.on_kendaraan_selected)
        mixer_layout.addWidget(self.cb_plat_truk, 1)

        btn_tambah_armada = SecondaryButton("+ Armada")
        btn_tambah_armada.clicked.connect(self.quick_add_kendaraan)
        mixer_layout.addWidget(btn_tambah_armada)

        mixer_v_layout.addLayout(mixer_layout)

        # Alert Banner Truk
        self.frame_truk_status = QFrame()
        self.frame_truk_status.setObjectName("frameTrukStatus")
        self.frame_truk_status.setVisible(False)
        f_lay = QHBoxLayout(self.frame_truk_status)
        f_lay.setContentsMargins(10, 6, 10, 6)
        f_lay.setSpacing(10)

        self.lbl_truk_status_desc = QLabel()
        self.lbl_truk_status_desc.setObjectName("lblTrukStatusDesc")
        self.lbl_truk_status_desc.setWordWrap(True)
        self.lbl_truk_status_desc.setStyleSheet("background: transparent; border: none;")
        f_lay.addWidget(self.lbl_truk_status_desc, 1)

        self.btn_truk_kembali = SecondaryButton("🔄 Set Standby")
        self.btn_truk_kembali.setFixedHeight(28)
        self.btn_truk_kembali.clicked.connect(self.set_truk_terpilih_kembali)
        f_lay.addWidget(self.btn_truk_kembali)

        mixer_v_layout.addWidget(self.frame_truk_status)
        grid.addLayout(mixer_v_layout, 9, 1)

        # 11. Driver
        grid.addWidget(QLabel("Nama Driver:"), 10, 0, Qt.AlignVCenter)
        self.txt_driver = QLineEdit()
        self.txt_driver.setPlaceholderText("Nama pengemudi truk mixer")
        grid.addWidget(self.txt_driver, 10, 1)

        # 12. Catatan
        grid.addWidget(QLabel("Catatan:"), 11, 0, Qt.AlignVCenter)
        self.txt_catatan = QLineEdit()
        self.txt_catatan.toPlainText = self.txt_catatan.text
        self.txt_catatan.setPlaceholderText("Slump tes, instruksi lapangan, dsb (opsional)")
        grid.addWidget(self.txt_catatan, 11, 1)

        # 13. Opsi Surat Jalan (Hide Harga)
        grid.addWidget(QLabel("Surat Jalan:"), 12, 0, Qt.AlignVCenter)
        self.chk_hide_harga_sj = QCheckBox("Sembunyikan Harga di Cetakan Surat Jalan")
        self.chk_hide_harga_sj.setChecked(False)
        self.chk_hide_harga_sj.setCursor(Qt.PointingHandCursor)
        grid.addWidget(self.chk_hide_harga_sj, 12, 1)

        form_layout.addLayout(grid)

        # POS Automation Notification Banner
        lbl_pos_notice = QLabel("💡 <b>Otomatisasi:</b> Saat klik <b>'Simpan & Potong Stok'</b>, stok material fisik langsung <b>berkurang</b> dan realisasi pengiriman ditambahkan ke kontrak.")
        lbl_pos_notice.setStyleSheet(f"""
            background-color: {styles.COLOR_INFO_BG};
            color: {styles.COLOR_INFO};
            border: 1px solid #BAE6FD;
            border-radius: 6px;
            padding: 6px 10px;
            font-size: 11px;
        """)
        lbl_pos_notice.setWordWrap(True)
        form_layout.addWidget(lbl_pos_notice)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        btn_reset = SecondaryButton("Reset Form")
        btn_reset.clicked.connect(self.reset_form)

        btn_simpan = PrimaryButton("Simpan & Potong Stok")
        btn_simpan.clicked.connect(self.simpan_pengiriman)

        btn_layout.addWidget(btn_reset)
        btn_layout.addWidget(btn_simpan)
        form_layout.addLayout(btn_layout)
        form_layout.addStretch()

        layout.addWidget(form_frame, 6)

        # Right: Live POS Financial Preview & Recipe Calculation
        right_container = QWidget()
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        # Card 1: Live POS Margin & Revenue Calculation
        fin_frame = QFrame()
        fin_frame.setProperty("class", "CardWidget")
        fin_layout = QVBoxLayout(fin_frame)
        fin_layout.setContentsMargins(14, 12, 14, 12)
        fin_layout.setSpacing(8)

        lbl_fin_title = QLabel("KALKULASI HPP, HARGA JUAL & MARGIN LABA (POS LIVE)")
        lbl_fin_title.setStyleSheet(f"font-weight: 700; color: {styles.COLOR_PRIMARY_DARK}; font-size: 12px;")
        fin_layout.addWidget(lbl_fin_title)

        kpi_grid = QGridLayout()
        kpi_grid.setSpacing(8)

        self.card_prev_hpp = StatCard("HPP / m³", "Rp 0", "HPP Material + Ops", "#64748B")
        self.card_prev_tot_hpp = StatCard("Total HPP Trip", "Rp 0", "HPP × Volume", "#475569")
        self.card_prev_rev = StatCard("Nilai Kiriman Trip", "Rp 0", "Harga Jual × Volume", "#2563EB")
        self.card_prev_margin = StatCard("Estimasi Laba Kotor", "Rp 0", "Margin: 0.0%", "#059669")

        for c in [self.card_prev_hpp, self.card_prev_tot_hpp, self.card_prev_rev, self.card_prev_margin]:
            c.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        kpi_grid.addWidget(self.card_prev_hpp, 0, 0)
        kpi_grid.addWidget(self.card_prev_tot_hpp, 0, 1)
        kpi_grid.addWidget(self.card_prev_rev, 1, 0)
        kpi_grid.addWidget(self.card_prev_margin, 1, 1)

        fin_layout.addLayout(kpi_grid)
        right_layout.addWidget(fin_frame)

        # Card 2: Live Material Recipe & Stock Check Preview
        preview_frame = QFrame()
        preview_frame.setProperty("class", "CardWidget")
        preview_layout = QVBoxLayout(preview_frame)
        preview_layout.setContentsMargins(14, 12, 14, 12)
        preview_layout.setSpacing(8)

        lbl_p_title = QLabel("PENGECEKAN KETERSEDIAAN STOK MATERIAL")
        lbl_p_title.setStyleSheet(f"font-weight: 700; color: {styles.COLOR_PRIMARY_DARK}; font-size: 12px;")
        preview_layout.addWidget(lbl_p_title)

        self.lbl_calc_desc = QLabel("Kebutuhan material berdasarkan resep mutu × volume pengiriman trip ini:")
        self.lbl_calc_desc.setStyleSheet(f"color: {styles.COLOR_TEXT_MUTED}; font-size: 11.5px;")
        preview_layout.addWidget(self.lbl_calc_desc)

        self.table_preview = ModernTableWidget(["Material", "Resep", "Butuh", "Stok Anda", "Status"])
        self.table_preview.verticalHeader().setDefaultSectionSize(32)
        self.table_preview.setMinimumHeight(150)
        
        header = self.table_preview.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Interactive)
        header.setSectionResizeMode(2, QHeaderView.Interactive)
        header.setSectionResizeMode(3, QHeaderView.Interactive)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        self.table_preview.setColumnWidth(1, 65)
        self.table_preview.setColumnWidth(2, 75)
        self.table_preview.setColumnWidth(3, 75)
        self.table_preview.setColumnWidth(4, 70)
        
        preview_layout.addWidget(self.table_preview)

        self.lbl_stock_status_box = QLabel("Status Ketersediaan: Stok Aman")
        self.lbl_stock_status_box.setStyleSheet(f"""
            background-color: {styles.COLOR_SUCCESS_BG};
            color: {styles.COLOR_SUCCESS};
            border: 1px solid #A7F3D0;
            border-radius: 6px;
            padding: 7px 10px;
            font-weight: 700;
            font-size: 11.5px;
        """)
        preview_layout.addWidget(self.lbl_stock_status_box)

        right_layout.addWidget(preview_frame)
        layout.addWidget(right_container, 5)

        scroll.setWidget(content_widget)
        tab_layout.addWidget(scroll)

    # ------------------------------------------
    # INVOICE & PROYEK SELECTION (SATU PINTU CERDAS)
    # ------------------------------------------
    @property
    def cb_invoice(self):
        """Properti kompatibilitas mundur untuk selector invoice"""
        return getattr(self, "cb_invoice_selector", None)

    def buka_form_buat_invoice(self):
        """Membuka dialog pembuatan invoice baru"""
        dlg = BuatInvoiceDialog(parent=self)
        if dlg.exec():
            self.refresh_all()
            self.data_changed.emit()
            if hasattr(dlg, "created_invoice_id") and dlg.created_invoice_id:
                inv = invoice_service.get_invoice_by_id(dlg.created_invoice_id)
                if inv and inv.get("proyek_id"):
                    idx = self.cb_proyek.findData(inv["proyek_id"])
                    if idx >= 0:
                        self.cb_proyek.setCurrentIndex(idx)
                        self.on_proyek_selected()

    def on_invoice_selected(self):
        """Metode kompatibilitas mundur"""
        self.on_proyek_selected()

    def apply_invoice_data(self, inv):
        """Terapkan data invoice kontrak ke form input pengiriman"""
        self.current_invoice_id = inv["id"]

        # Sinkronkan Mutu Beton
        m_id = inv.get("mutu_beton_id")
        if m_id:
            idx_m = self.cb_mutu.findData(m_id)
            if idx_m >= 0:
                self.cb_mutu.setCurrentIndex(idx_m)

        # Sinkronkan Harga Jual
        h_jual = float(inv.get("harga_per_m3") or 0)
        if h_jual > 0:
            self.spin_harga_jual.setValue(h_jual)

        # Sinkronkan Tipe Proyek
        self.set_tipe_proyek(inv.get("tipe_proyek") or "luar")

        # Tampilkan Status Banner Kontrak
        vol_total = float(inv.get("volume_total") or 0)
        vol_kirim = float(inv.get("volume_terkirim") or 0)
        sisa_vol = float(inv.get("sisa_volume") or 0)
        no_inv = inv.get("no_invoice") or "-"
        jml_kirim = int(inv.get("jumlah_kiriman") or 0)

        default_trip_vol = min(2.0, sisa_vol) if sisa_vol > 0 else 2.0
        self.spin_vol.setValue(default_trip_vol)

        sisa_color = "#15803D" if sisa_vol <= 0.001 else "#B45309"
        self.lbl_inv_status_desc.setText(
            f"📋 Terkait Kontrak: <b>{no_inv}</b> | Total Kontrak: <b>{styles.format_number(vol_total, 2)} m³</b> | "
            f"Realisasi: <b>{styles.format_number(vol_kirim, 2)} m³</b> ({jml_kirim} trip) | "
            f"Sisa Volume: <b style='color: {sisa_color};'>{styles.format_number(sisa_vol, 2)} m³</b><br>"
            f"<span style='color: #1E3A8A;'>⚡ Pengiriman trip ini otomatis memotong stok fisik material & mengurangi sisa volume kontrak.</span>"
        )
        self.frame_inv_status.setVisible(True)
        self.calculate_live_preview()

    def on_mutu_selected(self):
        mutu_id = self.cb_mutu.currentData()
        if not mutu_id:
            return
        matched = next((m for m in self.mutu_list if m["id"] == mutu_id), None)
        # Jika bukan invoice kontrak (mode kirim bebas), otomatis isi default harga standar mutu
        if matched and float(matched.get("harga_jual_per_m3") or 0) > 0 and not getattr(self, "current_invoice_id", None):
            self.spin_harga_jual.setValue(float(matched["harga_jual_per_m3"]))
        self.calculate_live_preview()

    def calculate_live_preview(self):
        if hasattr(self, "preview_timer"):
            self.preview_timer.start(35)
        else:
            self._do_calculate_live_preview()

    def _do_calculate_live_preview(self):
        mutu_id = self.cb_mutu.currentData()
        vol = self.spin_vol.value()
        h_jual = self.spin_harga_jual.value()

        if not mutu_id or vol <= 0:
            self.table_preview.setRowCount(0)
            self.card_prev_hpp.update_value("Rp 0")
            self.card_prev_tot_hpp.update_value("Rp 0")
            self.card_prev_rev.update_value("Rp 0")
            self.card_prev_margin.update_value("Rp 0")
            return

        preview_items = produksi_service.preview_kebutuhan_material(mutu_id, vol, user_id=self.current_user_id)
        
        self.table_preview.setUpdatesEnabled(False)
        self.table_preview.setRowCount(len(preview_items))

        all_sufficient = True
        insufficient_materials = []

        try:
            for r_idx, item in enumerate(preview_items):
                self.table_preview.setItem(r_idx, 0, QTableWidgetItem(f"{item['material_nama']} ({item['material_satuan']})"))
                
                resep_item = QTableWidgetItem(f"{styles.format_number(item['jumlah_per_m3'], 2)}")
                resep_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table_preview.setItem(r_idx, 1, resep_item)

                butuh_item = QTableWidgetItem(f"{styles.format_number(item['kebutuhan'], 2)}")
                butuh_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                butuh_item.setForeground(Qt.darkBlue)
                self.table_preview.setItem(r_idx, 2, butuh_item)

                stk_item = QTableWidgetItem(f"{styles.format_number(item['stok_saat_ini'], 2)}")
                stk_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.table_preview.setItem(r_idx, 3, stk_item)

                cukup = bool(item["cukup"])
                if not cukup:
                    all_sufficient = False
                    insufficient_materials.append(item["material_nama"])

                badge = BadgeLabel("Cukup" if cukup else "Kurang", "success" if cukup else "danger")
                self.table_preview.setCellWidget(r_idx, 4, badge)
        finally:
            self.table_preview.setUpdatesEnabled(True)

        if all_sufficient:
            self.lbl_stock_status_box.setText("Seluruh material mencukupi untuk volume pengiriman ini.")
            self.lbl_stock_status_box.setStyleSheet(f"""
                background-color: {styles.COLOR_SUCCESS_BG};
                color: {styles.COLOR_SUCCESS};
                border: 1px solid #A7F3D0;
                border-radius: 6px;
                padding: 7px 10px;
                font-weight: 700;
                font-size: 11.5px;
            """)
        else:
            stok_nol_items = [item["material_nama"] for item in preview_items if float(item.get("stok_saat_ini") or 0) <= 0]
            if stok_nol_items:
                nol_str = ", ".join(stok_nol_items)
                self.lbl_stock_status_box.setText(f"⛔ PERINGATAN: Stok material habis / 0 ({nol_str})! Pengiriman tidak dapat diproses.")
            else:
                kurang_str = ", ".join(insufficient_materials)
                self.lbl_stock_status_box.setText(f"PERINGATAN: Stok material tidak mencukupi ({kurang_str})!")
            self.lbl_stock_status_box.setStyleSheet(f"""
                background-color: {styles.COLOR_DANGER_BG};
                color: {styles.COLOR_DANGER};
                border: 1px solid #FECACA;
                border-radius: 6px;
                padding: 7px 10px;
                font-weight: 700;
                font-size: 11.5px;
            """)

        calc_hpp = mutu_beton_service.calculate_mutu_hpp(mutu_id)
        hpp_m3 = calc_hpp["hpp_per_m3"]
        tot_hpp = hpp_m3 * vol
        tot_pendapatan = h_jual * vol
        laba_rp = tot_pendapatan - tot_hpp
        margin_pct = (laba_rp / tot_pendapatan * 100.0) if tot_pendapatan > 0 else 0.0

        self.card_prev_hpp.update_value(styles.format_rupiah(hpp_m3))
        self.card_prev_tot_hpp.update_value(styles.format_rupiah(tot_hpp))
        self.card_prev_rev.update_value(styles.format_rupiah(tot_pendapatan))
        self.card_prev_margin.update_value(styles.format_rupiah(laba_rp), f"Margin: {margin_pct:.1f}%")

    def get_tipe_proyek(self):
        if hasattr(self, "btn_tipe_dalam") and self.btn_tipe_dalam.isChecked():
            return "dalam"
        return "luar"

    def set_tipe_proyek(self, tipe):
        if str(tipe).lower() == "dalam":
            if hasattr(self, "btn_tipe_dalam"):
                self.btn_tipe_dalam.setChecked(True)
        else:
            if hasattr(self, "btn_tipe_luar"):
                self.btn_tipe_luar.setChecked(True)

    def on_proyek_selected(self):
        proyek_id = self.cb_proyek.currentData()
        if not proyek_id:
            typed = self.cb_proyek.currentText().strip().lower()
            if typed:
                matched_p = next((p for p in self.proyek_list if p["nama"].lower() == typed), None)
                if matched_p:
                    proyek_id = matched_p["id"]

        if not proyek_id:
            self.current_invoice_id = None
            if hasattr(self, "frame_inv_status"):
                self.frame_inv_status.setVisible(False)
            return

        matched = next((p for p in self.proyek_list if p["id"] == proyek_id), None)
        if matched:
            tipe = matched.get("tipe_proyek") or "luar"
            self.set_tipe_proyek(tipe)

        # Cek invoice aktif untuk proyek ini
        active_invs = invoice_service.get_active_invoices(proyek_id=proyek_id)
        if not active_invs:
            # Tidak ada kontrak: Mode Pengiriman Bebas / Langsung
            self.current_invoice_id = None
            self.frame_inv_status.setStyleSheet("""
                QFrame {
                    background-color: #F8FAFC;
                    border: 1px dashed #CBD5E1;
                    border-radius: 6px;
                    padding: 6px 10px;
                }
            """)
            self.lbl_inv_status_desc.setText(
                "⚡ <b>Pengiriman Langsung / Bebas (Tanpa Kontrak)</b><br>"
                "<span style='color: #64748B;'>Mutu beton dan harga ditentukan bebas untuk trip pengiriman ini.</span>"
            )
            self.frame_inv_status.setVisible(True)
            self.cb_mutu.setEnabled(True)
            self.spin_harga_jual.setEnabled(True)
            self.calculate_live_preview()
            return

        # Ada kontrak aktif untuk proyek ini
        self.frame_inv_status.setStyleSheet("""
            QFrame {
                background-color: #EFF6FF;
                border: 1.5px solid #93C5FD;
                border-radius: 6px;
                padding: 6px 10px;
            }
        """)

        # Terapkan otomatis kontrak aktif proyek ini (tanpa perlu dropdown kedua)
        self.apply_invoice_data(active_invs[0])

    def get_plat_truk(self) -> str:
        if not hasattr(self, "cb_plat_truk"):
            return ""
        data = self.cb_plat_truk.currentData()
        if data:
            return str(data).strip()
        text = self.cb_plat_truk.currentText().strip()
        if not text:
            return ""
        return text.split(" - ")[0].split(" (")[0].strip()

    def get_kendaraan_id(self) -> Optional[int]:
        plat = self.get_plat_truk()
        if not plat:
            return None
        kend = database.get_kendaraan_by_plat(plat)
        return kend["id"] if kend else None

    def on_kendaraan_selected(self):
        plat = self.get_plat_truk()
        if not plat:
            if hasattr(self, "frame_truk_status"):
                self.frame_truk_status.setVisible(False)
            return

        kend = database.get_kendaraan_by_plat(plat)
        if kend:
            if kend.get("driver_default") and not self.txt_driver.text().strip():
                self.txt_driver.setText(kend["driver_default"])

            st = str(kend.get("status") or "tersedia").lower()
            if hasattr(self, "frame_truk_status"):
                if st == "operasional":
                    ket = kend.get("keterangan_operasional") or "Sedang bertugas pengiriman lapangan"
                    self.lbl_truk_status_desc.setText(
                        f"⛔ <b>ARMADA SEDANG DIGUNAKAN:</b> {ket}"
                    )
                    self.lbl_truk_status_desc.setStyleSheet("color: #B91C1C; font-size: 11.5px; background: transparent; border: none;")
                    self.frame_truk_status.setStyleSheet("""
                        QFrame#frameTrukStatus {
                            background-color: #FEF2F2;
                            border: 1px solid #FECACA;
                            border-radius: 6px;
                        }
                    """)
                    self.btn_truk_kembali.setVisible(True)
                    self.frame_truk_status.setVisible(True)
                elif st == "maintenance":
                    self.lbl_truk_status_desc.setText(
                        "🟠 <b>ARMADA DALAM PERBAIKAN:</b> Sedang dalam perawatan / servis bengkel."
                    )
                    self.lbl_truk_status_desc.setStyleSheet("color: #B45309; font-size: 11.5px; background: transparent; border: none;")
                    self.frame_truk_status.setStyleSheet("""
                        QFrame#frameTrukStatus {
                            background-color: #FFFBEB;
                            border: 1px solid #FDE68A;
                            border-radius: 6px;
                        }
                    """)
                    self.btn_truk_kembali.setVisible(False)
                    self.frame_truk_status.setVisible(True)
                else:
                    self.frame_truk_status.setVisible(False)
        else:
            if hasattr(self, "frame_truk_status"):
                self.frame_truk_status.setVisible(False)

    def set_truk_terpilih_kembali(self):
        plat = self.get_plat_truk()
        if plat:
            database.update_status_operasional_kendaraan(plat, "tersedia", "Standby di Batching Plant")
            QMessageBox.information(
                self,
                "Truk Kembali ke Plant",
                f"Status armada '{plat}' berhasil diubah menjadi Siap / Standby di Plant."
            )
            self.refresh_all()
            self.data_changed.emit()

    def quick_add_kendaraan(self):
        from ui.kendaraan_view import KendaraanDialog
        dlg = KendaraanDialog(parent=self)
        if dlg.exec():
            self.refresh_all()
            self.data_changed.emit()
            k_list = database.get_all_kendaraan()
            if k_list:
                last_k = k_list[-1]
                idx = self.cb_plat_truk.findData(last_k["no_plat"])
                if idx >= 0:
                    self.cb_plat_truk.setCurrentIndex(idx)

    def reset_form(self):
        self.current_invoice_id = None
        self.spin_vol.setValue(2.0)
        self.txt_no_sj.clear()
        self.txt_tujuan.clear()
        if hasattr(self, "cb_plat_truk"):
            if self.cb_plat_truk.count() > 0:
                self.cb_plat_truk.setCurrentIndex(0)
            elif self.cb_plat_truk.lineEdit():
                self.cb_plat_truk.lineEdit().clear()
        self.txt_driver.clear()
        self.txt_catatan.clear()
        self.dt_tanggal.setDate(QDate.currentDate())
        self.set_tipe_proyek("luar")
        if hasattr(self, "chk_hide_harga_sj"):
            self.chk_hide_harga_sj.setChecked(False)
        self.on_proyek_selected()
        self.on_mutu_selected()
        self.on_kendaraan_selected()
        self.calculate_live_preview()

    def quick_add_proyek(self):
        from ui.master_data_view import ProyekDialog
        curr_text = self.cb_proyek.currentText().strip()
        init_name = curr_text if curr_text and self.cb_proyek.findText(curr_text) < 0 else ""
        dlg = ProyekDialog(initial_nama=init_name, parent=self)
        if dlg.exec():
            self.refresh_all()
            self.data_changed.emit()
            proyeks = proyek_service.get_all(only_active=True)
            if proyeks:
                target_id = getattr(dlg, "created_proyek_id", None) or proyeks[-1]["id"]
                idx = self.cb_proyek.findData(target_id)
                if idx >= 0:
                    self.cb_proyek.setCurrentIndex(idx)
                    self.on_proyek_selected()

    def simpan_pengiriman(self):
        inv_id = getattr(self, "current_invoice_id", None)
        mutu_id = self.cb_mutu.currentData()
        vol = self.spin_vol.value()
        harga_jual = self.spin_harga_jual.value()
        tanggal = self.dt_tanggal.date().toString("yyyy-MM-dd")
        no_sj = self.txt_no_sj.text().strip()
        tujuan = self.txt_tujuan.text().strip()
        plat = self.get_plat_truk()
        driver = self.txt_driver.text().strip()
        catatan = self.txt_catatan.toPlainText().strip()
        tipe_proyek = self.get_tipe_proyek()

        # Validasi Input Proyek
        typed_proyek_text = self.cb_proyek.currentText().strip()
        if not typed_proyek_text:
            QMessageBox.warning(self, "Peringatan", "Silakan pilih atau ketik Proyek Tujuan!")
            return

        proyek_id = self.cb_proyek.currentData()
        matched_pr = next(
            (p for p in self.proyek_list if p["nama"].lower() == typed_proyek_text.lower() or f"{p['nama']} ({p['lokasi'] or '-'})".lower() == typed_proyek_text.lower()), 
            None
        )
        if matched_pr:
            proyek_id = matched_pr["id"]
            if matched_pr.get("tipe_proyek") != tipe_proyek:
                proyek_service.save_proyek(
                    nama=matched_pr["nama"],
                    lokasi=matched_pr.get("lokasi") or "",
                    status=matched_pr.get("status") or "aktif",
                    keterangan=matched_pr.get("keterangan") or "",
                    proyek_id=proyek_id,
                    tipe_proyek=tipe_proyek
                )
        elif not proyek_id or (self.cb_proyek.currentIndex() >= 0 and self.cb_proyek.itemText(self.cb_proyek.currentIndex()) != typed_proyek_text):
            try:
                proyek_id = proyek_service.save_proyek(
                    nama=typed_proyek_text,
                    lokasi=tujuan if tujuan else "Lokasi Proyek",
                    status="aktif",
                    keterangan="Dibuat otomatis dari input pengiriman cor",
                    tipe_proyek=tipe_proyek
                )
                self.refresh_all()
                self.data_changed.emit()
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Gagal membuat proyek baru: {str(e)}")
                return

        if not mutu_id:
            QMessageBox.warning(self, "Peringatan", "Silakan pilih Mutu Beton!")
            return
        if not proyek_id:
            QMessageBox.warning(self, "Peringatan", "Silakan tentukan Proyek Pelanggan!")
            return
        if vol <= 0:
            QMessageBox.warning(self, "Peringatan", "Volume pengiriman harus lebih dari 0 m³!")
            return
        if harga_jual <= 0:
            QMessageBox.warning(self, "Peringatan", "Harga jual per m³ harus lebih dari Rp 0!")
            return

        # Validasi Armada
        if plat:
            kend = database.get_kendaraan_by_plat(plat)
            if kend:
                k_nama = kend.get("nama_kendaraan") or plat
                k_status = str(kend.get("status") or "tersedia").lower()

                if k_status == "operasional":
                    ket_tugas = kend.get("keterangan_operasional") or "Pengiriman cor lapangan"
                    msg_op = (
                        f"⛔ TRUK SEDANG DIGUNAKAN!\n\n"
                        f"Armada '{k_nama}' ({plat}) saat ini tercatat masih bertugas di lapangan.\n\n"
                        f"Rincian Tugas Saat Ini:\n"
                        f"• {ket_tugas}\n\n"
                        f"Truk yang sedang jalan TIDAK DAPAT DITUGASKAN untuk pengiriman baru sebelum kembali ke plant.\n\n"
                        f"Apakah armada ini sebenarnya SUDAH KEMBALI ke Batching Plant dan siap berangkat lagi?"
                    )
                    if confirm_dialog(self, "Konfirmasi Kepulangan Truk", msg_op):
                        database.update_status_operasional_kendaraan(plat, "tersedia", "Standby di Batching Plant")
                    else:
                        QMessageBox.warning(
                            self,
                            "Pengiriman Dibatalkan",
                            f"Transaksi pengiriman DIBATALKAN.\n\nSilakan pilih armada lain yang berstatus Standby."
                        )
                        return

                elif k_status == "maintenance":
                    if not confirm_dialog(
                        self,
                        "Peringatan Armada Servis",
                        f"⚠️ PERINGATAN KENDARAAN DALAM PERBAIKAN!\n\n"
                        f"Armada '{k_nama}' ({plat}) saat ini berstatus DALAM PERBAIKAN / SERVIS BENGKEL.\n\n"
                        f"Apakah Anda yakin tetap ingin menugaskan unit ini untuk pengiriman?"
                    ):
                        return
                elif k_status == "nonaktif":
                    if not confirm_dialog(
                        self,
                        "Peringatan Armada Nonaktif",
                        f"⚠️ PERINGATAN KENDARAAN NONAKTIF!\n\n"
                        f"Armada '{k_nama}' ({plat}) berstatus NONAKTIF / ARSIP.\n\n"
                        f"Apakah Anda yakin ingin mengaktifkan dan menugaskan unit ini?"
                    ):
                        return

        preview_items = produksi_service.preview_kebutuhan_material(mutu_id, vol, user_id=self.current_user_id)
        if not preview_items:
            QMessageBox.warning(self, "Peringatan", "Mutu beton ini belum memiliki komposisi resep material! Silakan atur di Master Data.")
            return

        kurang = [item for item in preview_items if not item["cukup"]]
        if kurang:
            stok_nol = [k for k in kurang if float(k.get("stok_saat_ini") or 0) <= 0]
            if stok_nol:
                nol_msg = "\n".join([
                    f"• {k['material_nama']}: Butuh {styles.format_number(k['kebutuhan'], 2)} {k['material_satuan']} (Sisa stok: 0 {k['material_satuan']})"
                    for k in stok_nol
                ])
                QMessageBox.critical(
                    self,
                    "Stok Material 0 - Tidak Bisa Lanjut",
                    f"Transaksi TIDAK DAPAT DILANJUTKAN!\n\n"
                    f"Stok material berikut bernilai 0 (habis):\n\n"
                    f"{nol_msg}\n\n"
                    f"Silakan lakukan pengadaan / input stok masuk material terlebih dahulu sebelum membuat pengiriman."
                )
                return

            kurang_msg = "\n".join([
                f"• {k['material_nama']}: Butuh {styles.format_number(k['kebutuhan'], 2)} {k['material_satuan']}, sisa stok hanya {styles.format_number(k['stok_saat_ini'], 2)} {k['material_satuan']}" 
                for k in kurang
            ])
            if not confirm_dialog(
                self, 
                "Konfirmasi Stok Kurang", 
                f"PERINGATAN: Sisa stok material berikut tidak mencukupi untuk volume penuh:\n\n"
                f"{kurang_msg}\n\n"
                f"Apakah Anda tetap ingin melanjutkan simpan (stok akan bernilai minus)?"
            ):
                return

        hide_harga_sj = 1 if hasattr(self, "chk_hide_harga_sj") and self.chk_hide_harga_sj.isChecked() else 0
        actual_inv_id = inv_id if (inv_id and inv_id != -1) else None

        try:
            ok, msg, p_id = produksi_service.simpan_pengiriman(
                tanggal=tanggal, mutu_beton_id=mutu_id, volume_m3=vol,
                proyek_id=proyek_id, tujuan_pengiriman=tujuan, no_surat_jalan=no_sj,
                no_plat_truk=plat, driver=driver, catatan=catatan,
                harga_jual_kustom=harga_jual,
                user_id=self.current_user_id,
                hide_harga_sj=hide_harga_sj,
                kendaraan_id=self.get_kendaraan_id(),
                invoice_id=actual_inv_id
            )
            if ok:
                self.reset_form()
                self.refresh_all()
                self.data_changed.emit()
                if p_id:
                    self.prompt_cetak_dokumen(p_id, msg)
            else:
                QMessageBox.warning(self, "Gagal", msg)
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Terjadi kesalahan: {str(e)}")

    # ------------------------------------------
    # TAB 2: RIWAYAT PENGIRIMAN
    # ------------------------------------------
    def setup_tab_riwayat(self):
        layout = QVBoxLayout(self.tab_riwayat)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        filter_frame = QFrame()
        filter_frame.setProperty("class", "CardWidget")
        filter_layout = QHBoxLayout(filter_frame)
        filter_layout.setContentsMargins(10, 8, 10, 8)
        filter_layout.setSpacing(8)

        filter_layout.addWidget(QLabel("Proyek:"))
        self.cb_filter_proyek = QComboBox()
        self.cb_filter_proyek.setView(QListView())
        filter_layout.addWidget(self.cb_filter_proyek)

        filter_layout.addWidget(QLabel("Mutu:"))
        self.cb_filter_mutu = QComboBox()
        self.cb_filter_mutu.setView(QListView())
        filter_layout.addWidget(self.cb_filter_mutu)

        filter_layout.addWidget(QLabel("Mulai:"))
        self.dt_f_start = QDateEdit()
        self.dt_f_start.setCalendarPopup(True)
        self.dt_f_start.setDate(QDate.currentDate().addMonths(-3))
        self.dt_f_start.setDisplayFormat("yyyy-MM-dd")
        filter_layout.addWidget(self.dt_f_start)

        filter_layout.addWidget(QLabel("Sampai:"))
        self.dt_f_end = QDateEdit()
        self.dt_f_end.setCalendarPopup(True)
        self.dt_f_end.setDate(QDate.currentDate())
        self.dt_f_end.setDisplayFormat("yyyy-MM-dd")
        filter_layout.addWidget(self.dt_f_end)

        self.txt_f_search = QLineEdit()
        self.txt_f_search.setPlaceholderText("Cari No SJ / Lokasi / Driver...")
        filter_layout.addWidget(self.txt_f_search)

        btn_apply = PrimaryButton("Filter")
        btn_apply.clicked.connect(self.load_riwayat)
        filter_layout.addWidget(btn_apply)

        btn_reset = SecondaryButton("Reset")
        btn_reset.clicked.connect(self.reset_filter_riwayat)
        filter_layout.addWidget(btn_reset)

        filter_layout.addStretch()

        # Tombol + Input Pengeluaran Solar di pojok kanan atas barisan filter
        self.btn_input_bbm = SuccessButton("⛽ + Input Pengeluaran Solar")
        self.btn_input_bbm.setFixedHeight(32)
        self.btn_input_bbm.setToolTip("Catat pemakaian solar operasional (langsung memotong stok fisik Solar)")
        self.btn_input_bbm.clicked.connect(self.buka_form_input_bbm)
        filter_layout.addWidget(self.btn_input_bbm)

        layout.addWidget(filter_frame)

        # Table Riwayat Pengiriman Grouped per Proyek / Invoice
        self.table_riwayat = ModernTableWidget([
            "No", "Nama Proyek", "Mutu", "Volume Terkirim / Kontrak", "Status Proyek", "Aksi"
        ])
        self.table_riwayat.setColumnWidth(0, 45)
        self.table_riwayat.setColumnWidth(2, 90)
        self.table_riwayat.setColumnWidth(3, 185)
        self.table_riwayat.setColumnWidth(4, 160)
        self.table_riwayat.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table_riwayat.horizontalHeader().setSectionResizeMode(5, QHeaderView.Fixed)
        self.table_riwayat.setColumnWidth(5, 185)
        self.table_riwayat.cellDoubleClicked.connect(self.on_table_row_double_clicked)
        layout.addWidget(self.table_riwayat)

    def buka_form_input_bbm(self):
        """Membuka dialog pencatatan pengeluaran BBM menyeluruh"""
        dlg = InputPengeluaranBBMDialog(parent=self)
        if dlg.exec():
            self.data_changed.emit()

    def buka_rincian_kiriman(self, row_data: dict):
        """Membuka dialog popup rincian kiriman proyek"""
        dlg = RincianKirimanProyekDialog(row_data, parent=self)
        dlg.exec()

    def on_table_row_double_clicked(self, row: int, column: int):
        """Ketuk dua kali baris tabel untuk langsung membuka rincian pengiriman & surat jalan"""
        if hasattr(self, "_riwayat_cache_data") and 0 <= row < len(self._riwayat_cache_data):
            self.buka_rincian_kiriman(self._riwayat_cache_data[row])

    def load_riwayat(self):
        pr_id = self.cb_filter_proyek.currentData()
        mt_id = self.cb_filter_mutu.currentData()
        s_date = self.dt_f_start.date().toString("yyyy-MM-dd")
        e_date = self.dt_f_end.date().toString("yyyy-MM-dd")
        search = self.txt_f_search.text().strip()

        data = produksi_service.get_riwayat_pengiriman_grouped(
            start_date=s_date, end_date=e_date,
            proyek_id=pr_id if pr_id != -1 else None,
            mutu_id=mt_id if mt_id != -1 else None,
            search=search if search else None
        )
        self._riwayat_cache_data = data

        self.table_riwayat.setRowCount(len(data))
        for r_idx, r in enumerate(data):
            # Col 0: No
            no_item = QTableWidgetItem(str(r_idx + 1))
            no_item.setTextAlignment(Qt.AlignCenter)
            self.table_riwayat.setItem(r_idx, 0, no_item)

            # Col 1: Nama Proyek
            p_nama = str(r["proyek_nama"])
            inv_no = r.get("no_invoice") or "-"
            p_item = QTableWidgetItem(p_nama)
            p_item.setToolTip(f"Proyek: {p_nama}\nLokasi: {r.get('proyek_lokasi') or '-'}\nInvoice: {inv_no}")
            self.table_riwayat.setItem(r_idx, 1, p_item)

            # Col 2: Mutu
            mutu_item = QTableWidgetItem(str(r["mutu_kode"]))
            mutu_item.setTextAlignment(Qt.AlignCenter)
            self.table_riwayat.setItem(r_idx, 2, mutu_item)

            # Col 3: Volume Terkirim / Kontrak
            vol_awal = float(r.get("total_volume_awal") or 0)
            vol_kirim = float(r.get("total_volume_terkirim") or 0)
            jml_trip = int(r.get("jumlah_trip") or 0)
            sisa_vol = float(r.get("sisa_volume") or 0)

            if vol_awal > 0 and abs(vol_awal - vol_kirim) > 0.001 and vol_kirim > 0:
                txt_vol = f"{styles.format_number(vol_kirim, 2)} / {styles.format_number(vol_awal, 2)} m³"
            elif vol_kirim > 0:
                txt_vol = f"{styles.format_number(vol_kirim, 2)} m³"
            else:
                txt_vol = f"0.00 / {styles.format_number(vol_awal, 2)} m³"

            vol_item = QTableWidgetItem(txt_vol)
            vol_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            vol_item.setToolTip(
                f"Total Sudah Dikirim: {styles.format_number(vol_kirim, 2)} m³\n"
                f"Total Kontrak: {styles.format_number(vol_awal, 2)} m³\n"
                f"Sisa Pengiriman: {styles.format_number(sisa_vol, 2)} m³\n"
                f"Jumlah Pengiriman: {jml_trip} Kali Trip"
            )
            self.table_riwayat.setItem(r_idx, 3, vol_item)

            # Col 4: Status Proyek
            st_str = r.get("status_proyek") or "Dalam Pengiriman"
            is_done = (st_str.lower() == "selesai" or sisa_vol <= 0.001)
            if is_done:
                badge_text = "✅ Selesai"
                badge_type = "success"
            else:
                badge_text = f"⏳ Dalam Pengiriman ({styles.format_number(sisa_vol, 2)} m³)"
                badge_type = "info"
            self.table_riwayat.setCellWidget(r_idx, 4, BadgeLabel(badge_text, badge_type))

            # Col 5: Aksi (Kiriman, Invoice)
            act_widget = QWidget()
            act_lay = QHBoxLayout(act_widget)
            act_lay.setContentsMargins(3, 2, 3, 2)
            act_lay.setSpacing(6)

            # 1. Tombol Kiriman
            btn_kiriman = PrimaryButton(f"📦 Kiriman ({jml_trip})")
            btn_kiriman.setFixedHeight(26)
            btn_kiriman.setToolTip(f"Buka rincian {jml_trip} trip surat jalan, driver, plat truk proyek ini")
            btn_kiriman.clicked.connect(lambda _, row_data=r: self.buka_rincian_kiriman(row_data))

            # 2. Tombol Invoice
            btn_invoice = QPushButton("📄 Invoice")
            btn_invoice.setCursor(Qt.PointingHandCursor)
            btn_invoice.setFixedHeight(26)
            btn_invoice.setStyleSheet("""
                QPushButton {
                    background-color: #F5F3FF;
                    color: #4F46E5;
                    border: 1px solid #C7D2FE;
                    border-radius: 4px;
                    padding: 2px 8px;
                    font-size: 11px;
                    font-weight: 700;
                }
                QPushButton:hover {
                    background-color: #EEF2FF;
                    color: #3730A3;
                    border-color: #A5B4FC;
                }
            """)
            btn_invoice.setToolTip("Buka & Cetak Dokumen Invoice Kontrak di Google Chrome")
            btn_invoice.clicked.connect(lambda _, row_data=r: self.lihat_invoice(pengiriman_id=row_data.get("id"), invoice_id=row_data.get("invoice_id")))

            act_lay.addWidget(btn_kiriman)
            act_lay.addWidget(btn_invoice)
            self.table_riwayat.setCellWidget(r_idx, 5, act_widget)


    def reset_filter_riwayat(self):
        self.cb_filter_proyek.setCurrentIndex(0)
        self.cb_filter_mutu.setCurrentIndex(0)
        self.txt_f_search.clear()
        self.dt_f_start.setDate(QDate.currentDate().addMonths(-3))
        self.dt_f_end.setDate(QDate.currentDate())
        self.load_riwayat()

    def show_detail(self, row_data):
        dlg = DetailPengirimanDialog(row_data, parent=self)
        dlg.exec()

    def hapus_riwayat_group(self, row_data: dict):
        p_nama = row_data.get("proyek_nama") or "Proyek"
        inv_no = row_data.get("no_invoice") or "-"
        vol_awal = float(row_data.get("total_volume_awal") or 0)
        jml_trip = int(row_data.get("jumlah_trip") or 0)

        msg = (
            f"Apakah Anda yakin ingin membatalkan/menghapus seluruh riwayat pengiriman untuk proyek ini:\n\n"
            f"Proyek: {p_nama}\n"
            f"Invoice: {inv_no}\n"
            f"Total Volume Kontrak: {styles.format_number(vol_awal, 2)} m³\n"
            f"Jumlah Trip Tercatat: {jml_trip} trip\n\n"
            f"Seluruh stok material fisik yang telah terpotong pada pengiriman proyek ini akan DIKEMBALIKAN ke gudang."
        )
        if confirm_dialog(self, "Konfirmasi Pembatalan Riwayat Pengiriman", msg):
            ok, res_msg = produksi_service.hapus_riwayat_proyek_group(
                proyek_id=row_data.get("proyek_id"),
                invoice_id=row_data.get("invoice_id"),
                user_id=self.current_user_id
            )
            if ok:
                QMessageBox.information(self, "Sukses", res_msg)
                self.refresh_all()
                self.data_changed.emit()
            else:
                QMessageBox.warning(self, "Gagal", res_msg)

    def hapus_pengiriman(self, row_data):
        msg = (
            f"Apakah Anda yakin ingin membatalkan/menghapus pengiriman ini:\n\n"
            f"No Surat Jalan: {row_data.get('no_surat_jalan') or '-'}\n"
            f"Proyek: {row_data.get('proyek_nama') or '-'}\n"
            f"Volume: {styles.format_number(row_data.get('volume_m3') or 0, 2)} m³\n"
            f"Total Tagihan: {styles.format_rupiah(row_data.get('total_pendapatan') or 0)}\n\n"
            f"Stok material fisik akan DIKEMBALIKAN ke gudang dan sisa volume invoice akan DIHITUNG ULANG."
        )
        if confirm_dialog(self, "Konfirmasi Pembatalan Pengiriman", msg):
            ok, res_msg = produksi_service.hapus_pengiriman(row_data["id"], user_id=self.current_user_id)
            if ok:
                QMessageBox.information(self, "Sukses", res_msg)
                self.refresh_all()
                self.data_changed.emit()
            else:
                QMessageBox.warning(self, "Gagal", res_msg)

    def refresh_all(self):
        self.mutu_list = mutu_beton_service.get_all()
        self.proyek_list = proyek_service.get_all(only_active=True)
        all_proyeks = proyek_service.get_all()
        self.active_invoices = invoice_service.get_active_invoices()

        # Update Dropdown Mutu
        cur_mutu = self.cb_mutu.currentData()
        self.cb_mutu.blockSignals(True)
        self.cb_mutu.clear()
        for m in self.mutu_list:
            self.cb_mutu.addItem(f"{m['kode']} ({m['nama'] or '-'})", m["id"])
        if cur_mutu:
            idx = self.cb_mutu.findData(cur_mutu)
            if idx >= 0: self.cb_mutu.setCurrentIndex(idx)
        self.cb_mutu.blockSignals(False)

        # Update Dropdown Proyek
        cur_pr = self.cb_proyek.currentData()
        cur_text = self.cb_proyek.currentText()
        self.cb_proyek.clear()
        for p in self.proyek_list:
            self.cb_proyek.addItem(f"{p['nama']} ({p['lokasi'] or '-'})", p["id"])
        if cur_pr:
            idx = self.cb_proyek.findData(cur_pr)
            if idx >= 0: 
                self.cb_proyek.setCurrentIndex(idx)
            elif cur_text:
                self.cb_proyek.setEditText(cur_text)
        elif cur_text:
            self.cb_proyek.setEditText(cur_text)

        self.cb_filter_proyek.clear()
        self.cb_filter_proyek.addItem("Semua Proyek", -1)
        for p in all_proyeks:
            self.cb_filter_proyek.addItem(p["nama"], p["id"])

        self.cb_filter_mutu.clear()
        self.cb_filter_mutu.addItem("Semua Mutu", -1)
        for m in self.mutu_list:
            self.cb_filter_mutu.addItem(m["kode"], m["id"])

        # Update dropdown armada kendaraan mixer
        try:
            kendaraan_list = database.get_all_kendaraan()
            cur_plat = self.get_plat_truk()
            if hasattr(self, "cb_plat_truk"):
                self.cb_plat_truk.blockSignals(True)
                self.cb_plat_truk.clear()
                for k in kendaraan_list:
                    np = k.get("no_plat") or ""
                    nm = k.get("nama_kendaraan") or ""
                    st = str(k.get("status") or "tersedia").lower()
                    label = f"{np} - {nm}" if nm else np
                    if st == "operasional":
                        label += "  [SEDANG DIGUNAKAN]"
                    elif st == "maintenance":
                        label += "  [SEDANG SERVIS]"
                    elif st == "nonaktif":
                        label += "  [NONAKTIF]"
                    self.cb_plat_truk.addItem(label, np)
                if cur_plat:
                    idx = self.cb_plat_truk.findData(cur_plat)
                    if idx >= 0:
                        self.cb_plat_truk.setCurrentIndex(idx)
                    elif self.cb_plat_truk.lineEdit():
                        self.cb_plat_truk.lineEdit().setText(cur_plat)
                self.cb_plat_truk.blockSignals(False)
        except Exception:
            pass

        self.on_invoice_selected()
        self.on_mutu_selected()
        self.on_kendaraan_selected()
        self.load_riwayat()

    # ------------------------------------------
    # LIHAT / CETAK SURAT JALAN PDF (CHROME)
    # ------------------------------------------
    def lihat_surat_jalan(self, pengiriman_id: int):
        """Mencetak Surat Jalan ke file PDF dan membukanya langsung di Google Chrome untuk dilihat dan diunduh."""
        no_sj = ""
        try:
            riwayat = produksi_service.get_riwayat_pengiriman()
            p_data = next((x for x in riwayat if x["id"] == pengiriman_id), None)
            if p_data and p_data.get("no_surat_jalan"):
                no_sj = re.sub(r'[\\/*?:"<>| ]', '_', str(p_data["no_surat_jalan"]))
        except Exception:
            pass

        base_name = f"Surat_Jalan_{no_sj}" if no_sj else f"Surat_Jalan_{pengiriman_id}"
        temp_dir = os.path.join(tempfile.gettempdir(), "akp_surat_jalan")
        os.makedirs(temp_dir, exist_ok=True)

        filepath = os.path.join(temp_dir, f"{base_name}.pdf")
        try:
            if os.path.exists(filepath):
                with open(filepath, "a"):
                    pass
        except (PermissionError, OSError):
            filepath = os.path.join(temp_dir, f"{base_name}_{datetime.now().strftime('%H%M%S')}.pdf")

        ok, result = export_service.cetak_surat_jalan_pdf(filepath, pengiriman_id)

        if ok:
            opened, msg = export_service.open_pdf_document(filepath)
            if not opened:
                QMessageBox.warning(self, "Peringatan", f"PDF berhasil dibuat tetapi gagal dibuka secara otomatis: {msg}")
        else:
            QMessageBox.critical(
                self,
                "Gagal Menampilkan Surat Jalan",
                f"❌ {result}"
            )

    cetak_surat_jalan = lihat_surat_jalan

    # ------------------------------------------
    # LIHAT / CETAK INVOICE PDF (CHROME)
    # ------------------------------------------
    def lihat_invoice(self, pengiriman_id: Optional[int] = None, invoice_id: Optional[int] = None):
        """Mencetak Invoice ke file PDF dan membukanya langsung di Google Chrome untuk dilihat dan dicetak."""
        no_doc = ""
        try:
            if invoice_id:
                inv = invoice_service.get_invoice_by_id(invoice_id)
                if inv and inv.get("no_invoice"):
                    no_doc = re.sub(r'[\\/*?:"<>| ]', '_', str(inv["no_invoice"]))
            if not no_doc and pengiriman_id:
                riwayat = produksi_service.get_riwayat_pengiriman()
                p_data = next((x for x in riwayat if x["id"] == pengiriman_id), None)
                if p_data and p_data.get("no_surat_jalan"):
                    no_doc = re.sub(r'[\\/*?:"<>| ]', '_', str(p_data["no_surat_jalan"]))
        except Exception:
            pass

        base_name = f"Invoice_{no_doc}" if no_doc else f"Invoice_{invoice_id or pengiriman_id}"
        temp_dir = os.path.join(tempfile.gettempdir(), "akp_invoice")
        os.makedirs(temp_dir, exist_ok=True)

        filepath = os.path.join(temp_dir, f"{base_name}.pdf")
        try:
            if os.path.exists(filepath):
                with open(filepath, "a"):
                    pass
        except (PermissionError, OSError):
            filepath = os.path.join(temp_dir, f"{base_name}_{datetime.now().strftime('%H%M%S')}.pdf")

        ok, result = export_service.cetak_invoice_pdf(filepath, pengiriman_id=pengiriman_id, invoice_id=invoice_id)

        if ok:
            opened, msg = export_service.open_pdf_document(filepath)
            if not opened:
                QMessageBox.warning(self, "Peringatan", f"PDF Invoice berhasil dibuat tetapi gagal dibuka secara otomatis: {msg}")
        else:
            QMessageBox.critical(
                self,
                "Gagal Menampilkan Invoice",
                f"❌ {result}"
            )

    cetak_invoice = lihat_invoice

    # ------------------------------------------
    # PROMPT PILIHAN CETAK PASCA SIMPAN
    # ------------------------------------------
    def prompt_cetak_dokumen(self, pengiriman_id: int, info_msg: str):
        """Dialog interaktif untuk mencetak Surat Jalan armada setelah simpan produksi kirim."""
        dlg = ModernDialog("Pengiriman Berhasil Disimpan", self, min_width=460)

        lbl_icon = QLabel("📋")
        lbl_icon.setStyleSheet("font-size: 36px;")
        lbl_icon.setAlignment(Qt.AlignCenter)

        lbl_title = QLabel("TRANSAKSI PENGIRIMAN BERHASIL TERCATAT")
        lbl_title.setStyleSheet("font-weight: 800; font-size: 14px; color: #0F172A;")
        lbl_title.setAlignment(Qt.AlignCenter)

        lbl_desc = QLabel(
            f"ID Transaksi: #{pengiriman_id}\n\n"
            f"{info_msg}\n\n"
            "Silakan cetak Surat Jalan untuk armada mixer pengiriman ini:"
        )
        lbl_desc.setStyleSheet("font-size: 12px; color: #334155; line-height: 1.4;")
        lbl_desc.setAlignment(Qt.AlignCenter)
        lbl_desc.setWordWrap(True)

        dlg.content_layout.addWidget(lbl_icon)
        dlg.content_layout.addWidget(lbl_title)
        dlg.content_layout.addWidget(lbl_desc)

        btn_box = QVBoxLayout()
        btn_box.setSpacing(8)

        btn_sj = SuccessButton("📋 Buka & Cetak SURAT JALAN (PDF)")
        btn_sj.setFixedHeight(40)
        btn_sj.setStyleSheet(btn_sj.styleSheet() + "font-size: 13px; font-weight: 700;")

        def on_open_sj():
            dlg.accept()
            self.lihat_surat_jalan(pengiriman_id)

        btn_sj.clicked.connect(on_open_sj)
        btn_box.addWidget(btn_sj)

        dlg.content_layout.addLayout(btn_box)

        dlg.btn_save.setVisible(False)
        dlg.btn_cancel.setText("Selesai (Tutup)")
        dlg.exec()
