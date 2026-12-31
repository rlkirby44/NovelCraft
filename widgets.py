import re
from PyQt6.QtWidgets import (
    QSplitter, QSplitterHandle, QTreeWidget, QTextEdit, QLabel, QLineEdit, QApplication
)
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QFont, QTextCursor, QTextCharFormat, QAction, QColor, QBrush
from highlighter import SpellCheckHighlighter
import config


def count_words(text):
    """Counts words split by spaces or dashes, skipping bare punctuation such as * * *."""
    return sum(1 for token in re.split(r"[\s\u2013\u2014]+", text) if any(c.isalnum() for c in token))


def next_match(matches, pos):
    """First (start, end) match starting at or after pos, wrapping round to the first match."""
    return next((m for m in matches if m[0] >= pos), matches[0])


def previous_match(matches, pos):
    """Last (start, end) match starting before pos, wrapping round to the last match."""
    return next((m for m in reversed(matches) if m[0] < pos), matches[-1])


class EqualizingSplitterHandle(QSplitterHandle):
    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            splitter = self.splitter()
            splitter.setSizes([100] * splitter.count())
            return
        super().mouseDoubleClickEvent(event)


class EqualizingSplitter(QSplitter):
    def createHandle(self):
        return EqualizingSplitterHandle(self.orientation(), self)


class ChapterTreeWidget(QTreeWidget):
    emptySpaceDoubleClicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.moving_item = None
        self.original_index = -1

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            item = self.itemAt(event.pos())
            if item is None:
                self.emptySpaceDoubleClicked.emit()
                return
        super().mouseDoubleClickEvent(event)

    def start_detached_move(self, item):
        self.moving_item = item
        self.original_index = self.indexOfTopLevelItem(item)
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.setMouseTracking(True)

    def mouseMoveEvent(self, event):
        if self.moving_item:
            target_item = self.itemAt(event.pos())
            if target_item and target_item != self.moving_item:
                target_index = self.indexOfTopLevelItem(target_item)
                current_index = self.indexOfTopLevelItem(self.moving_item)
                if target_index != current_index:
                    self.takeTopLevelItem(current_index)
                    self.insertTopLevelItem(target_index, self.moving_item)
                    self.setCurrentItem(self.moving_item)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if self.moving_item:
            if event.button() == Qt.MouseButton.LeftButton:
                self.moving_item = None
                self.setCursor(Qt.CursorShape.ArrowCursor)
                self.setMouseTracking(False)

                parent_app = self.window()
                if hasattr(parent_app, 'mark_dirty'):
                    parent_app.mark_dirty(True)

                event.accept()
                return
            elif event.button() == Qt.MouseButton.RightButton:
                self.cancel_move()
                event.accept()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if self.moving_item and event.key() == Qt.Key.Key_Escape:
            self.cancel_move()
            event.accept()
            return
        super().keyPressEvent(event)

    def cancel_move(self):
        if self.moving_item:
            current_index = self.indexOfTopLevelItem(self.moving_item)
            self.takeTopLevelItem(current_index)
            self.insertTopLevelItem(self.original_index, self.moving_item)
            self.moving_item = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.setMouseTracking(False)


class SearchLineEdit(QLineEdit):
    """Search box: Enter = next match, Shift+Enter = previous match, Esc = close search."""
    nextRequested = pyqtSignal()
    previousRequested = pyqtSignal()
    escapePressed = pyqtSignal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.previousRequested.emit()
            else:
                self.nextRequested.emit()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.escapePressed.emit()
            return
        super().keyPressEvent(event)


class IndentedTextEditor(QTextEdit):
    focused = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.indent_pixels = config.EDITOR_INDENT_PIXELS
        self.current_item = None

        font = QFont(config.EDITOR_FONT_FAMILY, config.EDITOR_FONT_SIZE)
        self.setFont(font)
        self.document().setDefaultFont(font)

        # Word count sits in a strip reserved below the text, so it never covers the writing
        self.word_count_label = QLabel(self)
        self.word_count_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.word_count_label.setStyleSheet(
            f"font-size: {config.WORD_COUNT_FONT_SIZE}px; background: transparent;"
        )

        self.setViewportMargins(
            config.EDITOR_SIDE_MARGIN, 0, config.EDITOR_SIDE_MARGIN, config.WORD_COUNT_HEIGHT
        )

        # Listen to the document, not the editor: the app blocks editor signals while loading chapters
        self.document().contentsChanged.connect(self.update_word_count)
        self.update_word_count()

        # Formats used to paint search matches (the current match is drawn stronger)
        match_color = QColor(config.SEARCH_MATCH_COLOR)
        match_color.setAlpha(config.SEARCH_MATCH_ALPHA)
        self.search_match_format = QTextCharFormat()
        self.search_match_format.setBackground(QBrush(match_color))
        self.search_current_format = QTextCharFormat()
        self.search_current_format.setBackground(QBrush(QColor(config.SEARCH_MATCH_COLOR)))
        self.search_current_format.setForeground(QBrush(QColor(config.SEARCH_CURRENT_TEXT_COLOR)))

        self.highlighter = SpellCheckHighlighter(self)
        self.cursorPositionChanged.connect(self.highlighter.rehighlight)

    def update_word_count(self):
        count = count_words(self.toPlainText())
        noun = "word" if count == 1 else "words"
        self.word_count_label.setText(f"{count:,} {noun}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Keep the label under the text area, clear of the vertical scrollbar
        area = self.viewport().geometry()
        self.word_count_label.setGeometry(
            area.x(),
            area.y() + area.height(),
            area.width() + config.EDITOR_SIDE_MARGIN - config.WORD_COUNT_RIGHT_PADDING,
            config.WORD_COUNT_HEIGHT
        )

    def find_all(self, query):
        """Returns (start, end) document positions of every case-insensitive match of query."""
        matches = []
        if not query:
            return matches
        doc = self.document()
        cursor = doc.find(query, 0)
        while not cursor.isNull():
            matches.append((cursor.selectionStart(), cursor.selectionEnd()))
            cursor = doc.find(query, cursor)
        return matches

    def show_search_highlights(self, matches, current=-1):
        selections = []
        for i, (start, end) in enumerate(matches):
            cursor = QTextCursor(self.document())
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            selection = QTextEdit.ExtraSelection()
            selection.cursor = cursor
            selection.format = self.search_current_format if i == current else self.search_match_format
            selections.append(selection)
        self.setExtraSelections(selections)

    def clear_search_highlights(self):
        self.setExtraSelections([])

    def select_range(self, start, end):
        """Selects the text between two document positions and scrolls it into view."""
        cursor = QTextCursor(self.document())
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(cursor)
        # If the match is off-screen, scroll so it lands mid-pane with context around it
        rect = self.cursorRect()
        if rect.top() < 0 or rect.bottom() > self.viewport().height():
            bar = self.verticalScrollBar()
            bar.setValue(bar.value() + rect.center().y() - self.viewport().height() // 2)

    def set_font_size(self, size):
        font = self.font()
        font.setPointSize(size)
        self.setFont(font)
        self.document().setDefaultFont(font)

        cursor = self.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = QTextCharFormat()
        fmt.setFontPointSize(size)
        cursor.mergeCharFormat(fmt)
        cursor.clearSelection()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.apply_paragraph_indent()
        self.focused.emit(self)

    def keyPressEvent(self, event):
        ctrl_shift = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
        if event.key() == Qt.Key.Key_V and event.modifiers() == ctrl_shift:
            self.paste_plain_text()
            event.accept()
            return

        # Qt resets the block format instead of adding a paragraph when Enter is pressed on an
        # empty line that has a custom format (ours are all justified + indented), so insert the
        # paragraph ourselves. Shift+Enter (line break) is still left to Qt.
        no_extra_modifiers = (Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.KeypadModifier)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() in no_extra_modifiers:
            cursor = self.textCursor()
            cursor.beginEditBlock()  # the whole Enter press is a single undo step
            cursor.insertBlock()
            self.apply_paragraph_indent(cursor)
            cursor.endEditBlock()
            self.setTextCursor(cursor)  # also scrolls the new line into view
            event.accept()
            return

        if event.modifiers() == Qt.KeyboardModifier.NoModifier:
            cursor = self.textCursor()
            block = cursor.block()
            layout = block.layout()
            relative_pos = cursor.position() - block.position()
            line = layout.lineForTextPosition(relative_pos)

            if event.key() == Qt.Key.Key_Down:
                if block.blockNumber() == self.document().blockCount() - 1:
                    if line and line.lineNumber() == layout.lineCount() - 1:
                        if not cursor.atEnd():
                            cursor.movePosition(QTextCursor.MoveOperation.End)
                            self.setTextCursor(cursor)
                            return

            elif event.key() == Qt.Key.Key_Up:
                if block.blockNumber() == 0:
                    if line and line.lineNumber() == 0:
                        if cursor.position() > 0:
                            cursor.movePosition(QTextCursor.MoveOperation.Start)
                            self.setTextCursor(cursor)
                            return

        super().keyPressEvent(event)
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.apply_paragraph_indent()

    def paste_plain_text(self):
        """Pastes the clipboard as plain text, dropping fonts, colours and other source formatting."""
        text = QApplication.clipboard().text()
        if text:
            self.insertPlainText(text)
            self.ensureCursorVisible()

    def apply_paragraph_indent(self, cursor=None):
        if cursor is None:
            cursor = self.textCursor()
        fmt = cursor.blockFormat()
        fmt.setAlignment(Qt.AlignmentFlag.AlignJustify)
        if fmt.textIndent() != self.indent_pixels:
            fmt.setTextIndent(self.indent_pixels)
        cursor.setBlockFormat(fmt)

    def contextMenuEvent(self, event):
        menu = self.createStandardContextMenu()
        cursor = self.cursorForPosition(event.pos())
        cursor.select(QTextCursor.SelectionType.WordUnderCursor)
        word = cursor.selectedText().strip("' ")

        dictionary = self.highlighter.dictionary
        if dictionary and word and word not in self.highlighter.ignored_words and not dictionary.check(word):
            suggestions = dictionary.suggest(word)[:5]
            first_action = menu.actions()[0] if menu.actions() else None

            add_word_action = QAction(f"Add '{word}' to Dictionary", self)
            add_word_action.triggered.connect(lambda _, w=word: self.highlighter.add_ignored_word(w))

            if first_action:
                menu.insertAction(first_action, add_word_action)
                menu.insertSeparator(first_action)
            else:
                menu.addAction(add_word_action)

            if suggestions:
                for suggestion in (suggestions):
                    action = QAction(suggestion, self)
                    font = action.font()
                    font.setBold(True)
                    action.setFont(font)

                    target_cursor = QTextCursor(cursor)
                    action.triggered.connect(lambda _, s=suggestion, c=target_cursor: self.replace_word(c, s))

                    menu.insertAction(first_action if first_action else add_word_action, action)

                menu.insertSeparator(first_action if first_action else add_word_action)

        menu.exec(event.globalPos())

    def replace_word(self, cursor, new_word):
        cursor.insertText(new_word)


class ManuscriptTextEditor(IndentedTextEditor):
    """Custom text editor subclass to strictly track real user typing and edits."""
    def keyPressEvent(self, event):
        text_before = self.toPlainText()
        super().keyPressEvent(event)
        # Ctrl+A, Ctrl+C, Esc, or Backspace in an empty chapter all send key events but change
        # nothing, so only treat the key press as an edit if the text actually changed
        if self.toPlainText() != text_before:
            main_window = self.window()
            if main_window and not getattr(main_window, 'is_loading', False):
                if hasattr(main_window, 'mark_dirty'):
                    main_window.mark_dirty(True)
                if self.current_item:
                    self.current_item.setData(0, Qt.ItemDataRole.UserRole, self.toHtml())
