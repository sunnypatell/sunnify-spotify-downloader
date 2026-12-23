"""Hand-built widgets for the main window: the preview panel and what it shares with the card.

Everything here paints itself or is placed by a layout, so the window draws the
same on macOS, Windows and Linux, in a light or a dark OS theme. Type is sized
in pixels: a Qt point is one pixel on macOS and a third more elsewhere, which is
how one fixed-size window ends up with different text sizes per platform.
"""

from __future__ import annotations

import html
import math

from PyQt6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QStylePainter,
    QVBoxLayout,
    QWidget,
)

FONT_FAMILY = "Arial"  # the card's face; fontconfig maps it to a metric twin on Linux
WHITE = QColor(255, 255, 255)
GREEN = QColor(30, 215, 96)  # the Download button's green
VIOLET = QColor(112, 32, 213)  # the gradient's dark end
DEEP_VIOLET = QColor(25, 10, 70)  # that violet darkened, for shadows
NAVY = QColor(10, 15, 155)  # the stylesheet's colour for the card's buttons and link
YELLOW = QColor(250, 223, 11)  # and their hover colour


def ui_font(pixel_size: int, bold: bool = False) -> QFont:
    font = QFont(FONT_FAMILY)
    font.setPixelSize(pixel_size)
    font.setBold(bold)
    return font


def plain_tooltip(text: str) -> str:
    """Tooltip text shown as typed: a tooltip has no plain-text mode, so markup is escaped."""
    return f"<span>{html.escape(text)}</span>" if Qt.mightBeRichText(text) else text


def release_year(release_date: str) -> str:
    """The year of a "2020-03-20", "2020-03" or "2020" date; "" for anything else."""
    year = (release_date or "").strip()[:4]
    return year if len(year) == 4 and year.isascii() and year.isdigit() else ""


class ElidedLabel(QLabel):
    """One line of plain text that ends in an ellipsis instead of clipping or wrapping.

    text() stays the full string, which is what a screen reader gets; the full
    string is also the tooltip whenever it does not fit.
    """

    def __init__(self, font: QFont, parent: QWidget | None = None):
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFont(font)
        # the text never sets the width; the layout does
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        # room for scripts whose fallback font stands taller than the latin face
        return QSize(0, self.fontMetrics().height() + 6)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def setText(self, text: str) -> None:
        super().setText(text)
        self._sync_tooltip()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_tooltip()

    def is_elided(self) -> bool:
        return self.fontMetrics().horizontalAdvance(self.text()) > self.width()

    def _sync_tooltip(self) -> None:
        self.setToolTip(plain_tooltip(self.text()) if self.is_elided() else "")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setPen(WHITE)
        shown = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, self.width()
        )
        painter.drawText(self.rect(), self.alignment(), shown)


class WrappedLabel(QLabel):
    """Plain text that wraps across the lines its height allows, then ends in an ellipsis.

    The first line is centred in a band of first_line_height, so a one-line message
    sits exactly where a single-line row would put it. The full text is the tooltip
    whenever it does not all fit, and the context menu copies it.
    """

    def __init__(self, font: QFont, first_line_height: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFont(font)
        self._band = first_line_height
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def sizeHint(self) -> QSize:
        return QSize(0, self._band)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def setText(self, text: str) -> None:
        super().setText(text)
        self._sync_tooltip()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_tooltip()

    def _wrapped(self, text: str | None = None) -> list[str]:
        """The text broken at this width, one entry per line.

        Measured with the font metrics the painter draws with: a QTextLayout made
        without a paint device measures differently on Windows and wrapped short text.
        """
        metrics, width = self.fontMetrics(), max(1, self.width())
        out = []
        for paragraph in (self.text() if text is None else text).split("\n"):
            line = ""
            for word in paragraph.split():
                joined = f"{line} {word}" if line else word
                if metrics.horizontalAdvance(joined) <= width:
                    line = joined
                    continue
                if line:
                    out.append(line)
                # a word wider than the line (a path, a url) is broken where it has to be
                while len(word) > 1 and metrics.horizontalAdvance(word) > width:
                    cut = next(
                        (
                            n
                            for n in range(len(word) - 1, 0, -1)
                            if metrics.horizontalAdvance(word[:n]) <= width
                        ),
                        1,
                    )
                    out.append(word[:cut])
                    word = word[cut:]
                line = word
            out.append(line)
        return out

    def _line_slots(self) -> list[QRectF]:
        """Where each line goes: the first centred in the band, the rest below it."""
        spacing = self.fontMetrics().lineSpacing()
        first_top = (self._band - spacing) / 2
        slots = [QRectF(0, 0, self.width(), self._band)]
        top = first_top + spacing
        while top + spacing <= self.height():
            slots.append(QRectF(0, top, self.width(), spacing))
            top += spacing
        return slots

    def is_truncated(self) -> bool:
        return len(self._wrapped()) > len(self._line_slots())

    def _sync_tooltip(self) -> None:
        self.setToolTip(plain_tooltip(self.text()) if self.is_truncated() else "")

    def _cut(self, lines: list[str], room: int) -> list[str]:
        if len(lines) <= room:
            return lines
        rest = " ".join(lines[room - 1 :])
        end = self.fontMetrics().elidedText(rest, Qt.TextElideMode.ElideRight, self.width())
        return [*lines[: room - 1], end]

    def _shown(self) -> list[str]:
        """The lines to draw. Paragraphs share the room, so a long one never hides the next."""
        parts = [self._wrapped(paragraph) for paragraph in self.text().split("\n")]
        room, share = len(self._line_slots()), [1] * len(parts)
        while sum(share) < room:
            short = [i for i, part in enumerate(parts) if share[i] < len(part)]
            if not short:
                break
            share[min(short, key=share.__getitem__)] += 1
        lines = [line for part, n in zip(parts, share, strict=True) for line in self._cut(part, n)]
        return self._cut(lines, room)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setPen(WHITE)
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for line, slot in zip(self._shown(), self._line_slots(), strict=False):
            painter.drawText(slot, flags, line)

    def contextMenuEvent(self, event) -> None:
        if not self.text():
            return
        menu = QMenu(self)
        menu.addAction("Copy message", lambda: QApplication.clipboard().setText(self.text()))
        menu.exec(event.globalPos())


class ProgressLine(QProgressBar):
    """A thin rounded progress line, drawn here because the native bar differs on every OS."""

    THICKNESS = 4

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setTextVisible(False)
        self.setRange(0, 100)
        self.setValue(0)

    def sizeHint(self) -> QSize:
        return QSize(120, self.THICKNESS)

    def minimumSizeHint(self) -> QSize:
        return QSize(self.THICKNESS, self.THICKNESS)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        track = QRectF(self.rect())
        radius = track.height() / 2
        painter.setBrush(QColor(255, 255, 255, 70))
        painter.drawRoundedRect(track, radius, radius)
        span = self.maximum() - self.minimum()
        done = (self.value() - self.minimum()) / span if span > 0 else 0.0
        if done > 0:
            # never narrower than a dot, so the first percent is visible
            fill = QRectF(track)
            fill.setWidth(max(track.height(), track.width() * min(done, 1.0)))
            painter.setBrush(GREEN)
            painter.drawRoundedRect(fill, radius, radius)


class CheckBox(QCheckBox):
    """A checkbox drawn here: the native one is a different colour and shape on every OS."""

    BOX = 16
    GAP = 7
    PAD = 3  # room for the focus ring

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)  # repaint on enter and leave
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._keyboard_focus = False

    def sizeHint(self) -> QSize:
        metrics = self.fontMetrics()
        width = self.BOX + self.GAP + metrics.horizontalAdvance(self.text()) + 2 * self.PAD
        return QSize(width, max(self.BOX, metrics.height()) + 2 * self.PAD)

    def focusInEvent(self, event) -> None:
        # a ring for someone tabbing through, none for a click
        self._keyboard_focus = event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self._keyboard_focus = False
        super().focusOutEvent(event)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.5)
        top = (self.height() - self.BOX) / 2
        box = QRectF(self.PAD + 0.75, top + 0.75, self.BOX - 1.5, self.BOX - 1.5)
        if self.isChecked():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(WHITE)
            painter.drawRoundedRect(box, 4, 4)
            tick = QPainterPath(QPointF(box.left() + 3.4, box.top() + 7.6))
            tick.lineTo(box.left() + 6.2, box.top() + 10.4)
            tick.lineTo(box.left() + 11.2, box.top() + 4.6)
            pen = QPen(VIOLET, 2)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(tick)
        else:
            painter.setPen(QPen(WHITE, 1.5))
            painter.setBrush(QColor(255, 255, 255, 60 if self.underMouse() else 28))
            painter.drawRoundedRect(box, 4, 4)
        if self._keyboard_focus:
            painter.setPen(QPen(QColor(255, 255, 255, 170), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.setPen(WHITE)
        text_rect = self.rect().adjusted(self.PAD + self.BOX + self.GAP, 0, 0, 0)
        flags = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        painter.drawText(text_rect, flags, self.text())


class WheelSafeComboBox(QComboBox):
    """A combo box in a page that scrolls: the wheel scrolls the page, not the choice.

    Elsewhere a combo box takes the wheel, on Windows and Linux without even having the focus.
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        if self.focusPolicy() == Qt.FocusPolicy.WheelFocus:  # macOS has its own policy
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event) -> None:
        event.ignore()


class GearButton(QPushButton):
    """The settings button, with its gear drawn here.

    As a character the gear is a grey colour emoji on Windows whatever colour the
    stylesheet asks for, a plain glyph on macOS, and missing from some Linux font sets.
    """

    TEETH = 8

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)  # repaint on enter and leave
        self.setAccessibleName("Settings")

    def _gear(self, centre: QPointF, radius: float) -> QPainterPath:
        root = radius * 0.74
        points = []
        for tooth in range(self.TEETH):
            middle = 360 / self.TEETH * tooth
            for offset, reach in ((-15, root), (-8.5, radius), (8.5, radius), (15, root)):
                angle = math.radians(middle + offset)
                points.append(centre + QPointF(math.cos(angle), math.sin(angle)) * reach)
        gear = QPainterPath(points[0])
        for point in points[1:]:
            gear.lineTo(point)
        gear.closeSubpath()
        gear.addEllipse(centre, radius * 0.34, radius * 0.34)  # odd-even fill leaves the hole
        return gear

    def paintEvent(self, _event) -> None:
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ""
        painter = QStylePainter(self)
        # the stylesheet still draws the button itself, pressed state included
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        centre = QRectF(self.rect()).center()
        if self.isDown():
            centre += QPointF(1, 1)
        colour = YELLOW if self.underMouse() else NAVY
        pen = QPen(colour, 0.8)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(colour)
        painter.drawPath(self._gear(centre, min(self.width(), self.height()) * 0.36))


class CoverArt(QWidget):
    """Square album art with rounded corners; an empty record sleeve until the art arrives."""

    RADIUS = 14

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._image = QImage()
        self._fitted = QPixmap()
        self.setAccessibleName("Cover art")

    def set_image(self, image: QImage | None) -> None:
        self._image = image if image is not None and not image.isNull() else QImage()
        self._fitted = QPixmap()
        self.update()
        if self.parentWidget() is not None:
            self.parentWidget().update()  # the shadow under the art is the parent's to draw

    def has_image(self) -> bool:
        return not self._image.isNull()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fitted = QPixmap()

    def _fit(self) -> QPixmap:
        """The art cropped to the square and rounded once, at the screen's own pixel density."""
        ratio = self.devicePixelRatioF()
        side = QSize(round(self.width() * ratio), round(self.height() * ratio))
        if self._fitted.size() == side and self._fitted.devicePixelRatio() == ratio:
            return self._fitted
        scaled = self._image.scaled(
            side,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        left = (scaled.width() - side.width()) // 2
        top = (scaled.height() - side.height()) // 2
        scaled = scaled.copy(left, top, side.width(), side.height())
        canvas = QImage(side, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        # a brush fill rounds the corners smoothly; a clip path would leave them jagged
        painter.setBrush(QBrush(scaled))
        painter.drawRoundedRect(QRectF(canvas.rect()), self.RADIUS * ratio, self.RADIUS * ratio)
        painter.end()
        self._fitted = QPixmap.fromImage(canvas)
        self._fitted.setDevicePixelRatio(ratio)
        return self._fitted

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(self.rect())
        if self.has_image():
            painter.drawPixmap(0, 0, self._fit())
        else:
            self._paint_sleeve(painter, frame)
        # a hairline, so art the colour of the panel still has an edge
        painter.setPen(QPen(QColor(255, 255, 255, 46), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        edge = frame.adjusted(0.5, 0.5, -0.5, -0.5)
        painter.drawRoundedRect(edge, self.RADIUS - 0.5, self.RADIUS - 0.5)

    def _paint_sleeve(self, painter: QPainter, frame: QRectF) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 34))
        painter.drawRoundedRect(frame, self.RADIUS, self.RADIUS)
        centre = frame.center()
        side = min(frame.width(), frame.height())
        for share, alpha in ((0.29, 30), (0.105, 56), (0.02, 150)):  # disc, label, spindle
            painter.setBrush(QColor(255, 255, 255, alpha))
            painter.drawEllipse(centre, side * share, side * share)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        for share in (0.17, 0.23):  # grooves
            painter.drawEllipse(centre, side * share, side * share)


class Tag(QLabel):
    """A short value on a tinted pill, so it reads wherever on the gradient it lands."""

    def __init__(self, font: QFont, parent: QWidget | None = None):
        super().__init__(parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFont(font)

    def sizeHint(self) -> QSize:
        metrics = self.fontMetrics()
        return QSize(metrics.horizontalAdvance(self.text()) + 16, metrics.height() + 5)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        tint = QColor(DEEP_VIOLET)
        tint.setAlpha(95)
        painter.setBrush(tint)
        pill = QRectF(self.rect())
        painter.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
        painter.setPen(WHITE)
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())


class _PanelBody(QWidget):
    """The panel's contents at full size, so the drawer reveals them instead of squeezing them."""

    SHADOW_BLUR = 26
    SHADOW_DROP = 10

    def __init__(self, cover: CoverArt, parent: QWidget):
        super().__init__(parent)
        self._cover = cover
        self._shadow = QPixmap()

    def _cover_shadow(self) -> QPixmap:
        """A soft shadow for the cover, built once: stacked rounded rects fading outwards."""
        ratio = self.devicePixelRatioF()
        pad = self.SHADOW_BLUR
        size = QSize(self._cover.width() + 2 * pad, self._cover.height() + 2 * pad)
        device = size * ratio
        if self._shadow.size() == device and self._shadow.devicePixelRatio() == ratio:
            return self._shadow
        canvas = QImage(device, QImage.Format.Format_ARGB32_Premultiplied)
        canvas.setDevicePixelRatio(ratio)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        steps = pad
        for step in range(steps):
            grow = pad - step - 1
            colour = QColor(DEEP_VIOLET)
            colour.setAlphaF(0.55 * (2 * step + 1) / (steps * steps))
            painter.setBrush(colour)
            rect = QRectF(
                pad - grow,
                pad - grow,
                size.width() - 2 * (pad - grow),
                size.height() - 2 * (pad - grow),
            )
            painter.drawRoundedRect(rect, CoverArt.RADIUS + grow, CoverArt.RADIUS + grow)
        painter.end()
        self._shadow = QPixmap.fromImage(canvas)
        self._shadow.setDevicePixelRatio(ratio)
        return self._shadow

    def paintEvent(self, _event) -> None:
        if not self._cover.has_image():
            return  # an empty sleeve is a recess; only real art is lifted off the panel
        painter = QPainter(self)
        corner = self._cover.geometry().topLeft()
        painter.drawPixmap(
            corner.x() - self.SHADOW_BLUR,
            corner.y() - self.SHADOW_BLUR + self.SHADOW_DROP,
            self._cover_shadow(),
        )


class PreviewPanel(QFrame):
    """The drawer that slides out from behind the card and shows the track being downloaded."""

    OPEN_WIDTH = 350
    TUCK = 5  # how far the drawer sits under the card's right edge
    INSET = 28
    EMPTY_TITLE = "Nothing downloading yet"
    EMPTY_HINT = "Paste a Spotify link to start."

    def __init__(self, card: QWidget, card_progress: QWidget, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("previewPanel")  # the window stylesheet paints the gradient by this name
        height = card.height() - 20
        self.setGeometry(card.x() + card.width() - self.TUCK, card.y() + 10, 0, height)
        self.stackUnder(card)
        if self.devicePixelRatioF() >= 1:  # below that qt draws the shadow with coloured edges
            self.setGraphicsEffect(QGraphicsDropShadowEffect(blurRadius=25, xOffset=2, yOffset=2))
        self._open = False
        self._cover_url = ""
        self._animation: QPropertyAnimation | None = None

        self._cover = CoverArt()
        side = self.OPEN_WIDTH - self.TUCK - 2 * self.INSET
        self._cover.setFixedSize(side, side)
        # 19px bold is the smallest size wcag counts as large text
        self._title = ElidedLabel(ui_font(19, bold=True))
        self._artist = ElidedLabel(ui_font(14))
        self._year = Tag(ui_font(13))
        self._year.hide()  # no pill until there is a year to put in it
        self._progress = ProgressLine()
        self._progress.setFixedHeight(ProgressLine.THICKNESS)
        self._progress.setAccessibleName("Track download progress")

        self._body = _PanelBody(self._cover, self)
        self._body.setGeometry(0, 0, self.OPEN_WIDTH, height)
        # the line sits level with the card's own, so the two read as one across both tiles
        card_line_bottom = card.y() + card_progress.y() + card_progress.height()
        bottom = max(self.INSET, self.y() + height - card_line_bottom)
        column = QVBoxLayout(self._body)
        column.setContentsMargins(self.TUCK + self.INSET, self.INSET, self.INSET, bottom)
        column.setSpacing(0)
        column.addWidget(self._cover)
        column.addSpacing(14)
        column.addWidget(self._title)
        byline = QHBoxLayout()
        byline.setSpacing(12)
        byline.addWidget(self._artist, 1)
        byline.addWidget(self._year)
        column.addLayout(byline)
        column.addStretch(1)
        column.addWidget(self._progress)

        self._title.setText(self.EMPTY_TITLE)
        self._artist.setText(self.EMPTY_HINT)

    def is_open(self) -> bool:
        return self._open

    def set_open(self, open_: bool) -> None:
        self._open = open_
        end = QSize(self.OPEN_WIDTH if open_ else 0, self.height())
        if self._animation is not None:
            self._animation.stop()
        # zero is how a style says animations are switched off
        if self.style().styleHint(QStyle.StyleHint.SH_Widget_Animation_Duration) <= 0:
            self.resize(end)
            return
        self._animation = QPropertyAnimation(self, b"size", self)
        self._animation.setDuration(280 if open_ else 200)
        self._animation.setEasingCurve(
            QEasingCurve.Type.OutCubic if open_ else QEasingCurve.Type.InCubic
        )
        self._animation.setEndValue(end)
        self._animation.start()

    def show_track(
        self, title: str, artists: str, release_date: str = "", cover_url: str = ""
    ) -> None:
        """Put a track on the panel. Its art follows through show_cover once it is fetched."""
        if cover_url != self._cover_url or not cover_url:
            self._cover.set_image(None)  # never leave the previous track's art up
        self._cover_url = cover_url
        self._title.setText(title)
        self._artist.setText(artists)
        year = release_year(release_date)
        self._year.setText(year)
        self._year.setVisible(bool(year))
        full_date = (release_date or "").strip()
        self._year.setToolTip(f"Released {full_date}" if year and full_date != year else "")

    def wanted_cover(self) -> str:
        """The art still to fetch for the track on show, or "" when there is nothing to fetch."""
        return "" if self._cover.has_image() else self._cover_url

    def show_cover(self, cover_url: str, image: QImage) -> None:
        """Art that finished downloading; art for a track since replaced is dropped."""
        if cover_url and cover_url == self._cover_url:
            self._cover.set_image(image)

    def set_progress(self, percent: int) -> None:
        self._progress.setValue(percent)
