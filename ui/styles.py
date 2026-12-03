"""Cohesive dark-slate QSS theme for HeadMouse desktop application."""

APP_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0F172A;
    color: #E2E8F0;
    font-family: "Segoe UI", Arial, sans-serif;
    font-size: 13px;
}

#Sidebar {
    background-color: #111827;
    border-right: 1px solid #1E293B;
}

#BrandTitle {
    font-size: 20px;
    font-weight: 700;
    color: #38BDF8;
    padding: 4px 0;
}

#BrandSub {
    font-size: 11px;
    color: #94A3B8;
}

QPushButton#NavButton {
    text-align: left;
    padding: 11px 16px;
    border: none;
    border-radius: 8px;
    color: #CBD5E1;
    background-color: transparent;
    font-weight: 500;
}

QPushButton#NavButton:hover {
    background-color: #1E293B;
    color: #F8FAFC;
}

QPushButton#NavButton[active="true"] {
    background-color: #0284C7;
    color: #FFFFFF;
    font-weight: 600;
}

QFrame#Card {
    background-color: #1E293B;
    border: 1px solid #334155;
    border-radius: 10px;
}

QLabel#PageTitle {
    font-size: 22px;
    font-weight: 700;
    color: #F8FAFC;
}

QLabel#SectionTitle {
    font-size: 15px;
    font-weight: 600;
    color: #F1F5F9;
}

QLabel#MutedLabel {
    color: #94A3B8;
    font-size: 12px;
}

QPushButton {
    background-color: #334155;
    color: #F8FAFC;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 7px 14px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #475569;
}

QPushButton:disabled {
    background-color: #1E293B;
    color: #64748B;
    border-color: #334155;
}

QPushButton#PrimaryButton {
    background-color: #0284C7;
    border-color: #0EA5E9;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#PrimaryButton:hover {
    background-color: #0369A1;
}

QPushButton#SuccessButton {
    background-color: #059669;
    border-color: #10B981;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#SuccessButton:hover {
    background-color: #047857;
}

QPushButton#DangerButton {
    background-color: #B91C1C;
    border-color: #EF4444;
    color: #FFFFFF;
    font-weight: 600;
}

QPushButton#DangerButton:hover {
    background-color: #991B1B;
}

QTableWidget {
    background-color: #0F172A;
    alternate-background-color: #172033;
    gridline-color: #334155;
    border: 1px solid #334155;
    border-radius: 6px;
    selection-background-color: #0369A1;
}

QHeaderView::section {
    background-color: #1E293B;
    color: #CBD5E1;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid #334155;
    font-weight: 600;
}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit {
    background-color: #0F172A;
    color: #F1F5F9;
    border: 1px solid #475569;
    border-radius: 6px;
    padding: 5px 8px;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #38BDF8;
}

QCheckBox {
    spacing: 8px;
}

QStatusBar {
    background-color: #111827;
    color: #94A3B8;
    border-top: 1px solid #1E293B;
}
"""
