"""Click-to-sentence behavior in the window. Skipped unless PySide6 is installed."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QPoint, QSettings, Qt  # noqa: E402
    from PySide6.QtTest import QTest  # noqa: E402
    from PySide6.QtWidgets import QApplication  # noqa: E402

    from latin_reader_desktop.window import MainWindow  # noqa: E402
except ImportError as exc:  # missing system libraries for Qt, not a logic failure
    pytest.skip(f"Qt libraries are not available: {exc}", allow_module_level=True)


@pytest.fixture
def qapp(monkeypatch: pytest.MonkeyPatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    application = QApplication.instance()
    if application is None:
        application = QApplication([])
    QSettings("LatinReader", "LatinReader").setValue("prompted_for_model", True)
    return application


def test_click_chooses_the_sentence_and_leaves_the_caret_where_you_clicked(qapp) -> None:
    window = MainWindow()
    window.show()
    qapp.processEvents()
    text = "Aaa. Bbb. Ccc."
    window.editor.setPlainText(text)
    qapp.processEvents()

    clicked = text.index("B") + 1
    cursor = window.editor.textCursor()
    cursor.setPosition(clicked)
    point = window.editor.cursorRect(cursor).center()
    QTest.mouseClick(window.editor.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(point))
    qapp.processEvents()

    assert window._play_index == 1
    assert window.editor.textCursor().position() == clicked
    assert len(window.editor.extraSelections()) == 1

    typing = window.editor.textCursor()
    typing.setPosition(0)
    typing.insertText("X")
    qapp.processEvents()

    assert window._play_index == 1
    assert window._sentences[1].text == "Bbb."
    window.close()
