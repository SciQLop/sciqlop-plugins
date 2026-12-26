"""Small widgets that the form and the results share."""
from __future__ import annotations

import re
from html import escape
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMenu, QPushButton, QSizePolicy, QToolButton

_FIRST_SENTENCE = re.compile(r"(.+?[.!?])\s+(?=[A-Z])(.+)", re.DOTALL)


def menu_button(text: str, fill: Callable[[], None] = lambda: None, wide: bool = False) -> QPushButton:
    """A button that opens a menu, which `fill` can make each time. The arrow is written: that of the style is a mere dot on macOS."""
    button = QPushButton(f"{text} ▾")
    button.setAccessibleName(text)
    button.setStyleSheet("QPushButton::menu-indicator { image: none; width: 0; }")
    button.setMenu(QMenu(button))
    button.menu().aboutToShow.connect(fill)
    if wide:
        button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return button


def link_button(text: str) -> QToolButton:
    """For a shortcut that should not draw the eye like a button."""
    button = QToolButton(text=text, autoRaise=True)
    button.setStyleSheet("QToolButton { color: palette(link); padding-left: 0; }")
    return button


class Help(QLabel):
    """The first sentence, and the rest when asked. Written by anyone: never read as HTML."""

    def __init__(self, text: str):
        super().__init__(wordWrap=True, textFormat=Qt.RichText)
        self.setTextInteractionFlags(Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        self._text = text
        self.linkActivated.connect(self._show)
        self._show("less")

    def shown(self) -> str:
        return self._shown

    def _show(self, how_much: str) -> None:
        longer = _FIRST_SENTENCE.fullmatch(self._text)
        self._shown = longer[1] if longer and how_much == "less" else self._text
        other = "more" if how_much == "less" else "less"
        self.setText(escape(self._shown) + (f' <a href="{other}">{other.capitalize()}</a>' if longer else ""))
