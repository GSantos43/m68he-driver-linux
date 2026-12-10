import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QPushButton
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt
from m68he.profile_controls import AppSelect
from m68he.themes import OBSIDIAN_THEME


class ProfileSelectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = QWidget()
        self.window.resize(600, 600)
        layout = QVBoxLayout(self.window)
        self.select = AppSelect()
        self.select.set_theme(OBSIDIAN_THEME)
        layout.addWidget(self.select)
        layout.addStretch()
        self.select.addItem('Selecionar perfil…', None)
        self.select.addItem('Coding', 'coding')
        self.select.insertSeparator(2)
        self.select.addItem('Novo perfil', 'create')
        self.select.addItem('Configurar perfis', 'manage')
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.select.hidePopup()
        self.window.close()

    def test_short_menu_has_no_large_empty_area(self):
        self.select.showPopup()
        self.app.processEvents()
        self.assertLessEqual(self.select._popup.height(), 160)

    def test_click_still_selects_the_correct_profile(self):
        events = []
        self.select.activated.connect(lambda index: events.append(self.select.itemData(index)))
        self.select.showPopup()
        self.app.processEvents()
        button = next(b for b in self.select._popup.findChildren(QPushButton) if b.text() == 'Coding')
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertEqual(events, ['coding'])
        self.assertIsNone(self.select._popup)
