"""Tests for the hand-built window widgets: the preview panel and what the card shares with it.

Images are painted in memory; no network is touched.
"""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPoint, QSize, Qt
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QFrame, QWidget

import sunnify_ui as ui

LONG = "Several Species of Small Furry Animals Gathered Together in a Cave and Grooving with a Pict"
COVER_A = "https://covers.invalid/a"
COVER_B = "https://covers.invalid/b"


def solid(colour: str, width: int = 64, height: int = 64) -> QImage:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    return image


def is_green(colour: QColor) -> bool:
    return colour.green() > 170 and colour.red() < 110 and colour.blue() < 160


def build_stage():
    """A parent with a card and its progress line placed where the window puts them."""
    parent = QWidget()
    parent.resize(750, 500)
    card = QFrame(parent)
    card.setGeometry(30, 20, 320, 460)
    line = ui.ProgressLine(card)
    line.setGeometry(20, 410, 280, 4)
    panel = ui.PreviewPanel(card, line, parent)
    panel._body.layout().activate()
    return parent, card, line, panel


@pytest.fixture
def stage(qapp):
    return build_stage()


class TestReleaseYear:
    @pytest.mark.parametrize(
        ("date", "year"),
        [
            ("2020-03-20", "2020"),
            ("2020-03", "2020"),
            ("2020", "2020"),
            (" 1969-11-07 ", "1969"),
            ("", ""),
            (None, ""),
            ("unknown", ""),
            ("20<b>", ""),
            ("202", ""),
            ("١٩٩٩-01-01", ""),  # digits, but not a year this panel can lay out as one
        ],
    )
    def test_only_a_leading_four_digit_year_counts(self, date, year):
        assert ui.release_year(date) == year


class TestPlainTooltip:
    def test_plain_text_is_left_alone(self):
        assert ui.plain_tooltip("Tom & Jerry, B, C") == "Tom & Jerry, B, C"

    def test_markup_is_escaped_so_the_tooltip_shows_it_as_typed(self):
        assert "&lt;b&gt;A&lt;/b&gt;" in ui.plain_tooltip("<b>A</b>, B")


class TestWrappedLabel:
    SENTENCE = "the quick brown fox jumps over the lazy dog and keeps on running"

    @staticmethod
    def make(width=200, height=27 + 3 * 16, text=""):
        label = ui.WrappedLabel(ui.ui_font(13), 27)
        label.resize(width, height)
        label.setText(text)
        return label

    def test_short_text_is_one_line_with_no_tooltip(self, qapp):
        label = self.make(text="Tags added successfully")
        assert label._wrapped() == ["Tags added successfully"]
        assert not label.is_truncated()
        assert label.toolTip() == ""

    def test_long_text_wraps_onto_the_lines_below(self, qapp):
        label = self.make(height=400, text=self.SENTENCE)
        lines = label._wrapped()
        assert len(lines) > 1
        assert " ".join(lines) == self.SENTENCE
        assert all(label.fontMetrics().horizontalAdvance(line) <= 200 for line in lines)

    def test_the_line_count_follows_the_height(self, qapp):
        one = self.make(height=27)
        assert len(one._line_slots()) == 1
        more = self.make(height=27 + 3 * one.fontMetrics().lineSpacing())
        assert len(more._line_slots()) == 4

    def test_the_first_line_is_centred_in_its_band(self, qapp):
        """So a one-line message sits exactly where the single-line row put it."""
        label = self.make()
        assert label._line_slots()[0].center().y() == 27 / 2

    def test_text_that_does_not_fit_gets_a_tooltip_and_keeps_its_value(self, qapp):
        text = " ".join([self.SENTENCE] * 6)
        label = self.make(height=27, text=text)
        assert label.is_truncated()
        assert label.toolTip() == text
        assert label.text() == text

    def test_a_long_paragraph_does_not_hide_the_next_one(self, qapp):
        """A queue ends with one paragraph per link, and two deleted playlists need twice
        the lines there are: the second was never on screen."""
        text = "\n".join(["check 2 links:", f"A {self.SENTENCE * 3}", f"B {self.SENTENCE * 3}"])
        label = self.make(height=27 + 6 * 16, text=text)
        shown = label._shown()
        assert len(shown) == len(label._line_slots())
        assert [line[0] for line in shown if line[0] in "cAB"] == ["c", "A", "B"]
        assert label.text() == label.toolTip() == text

    def test_the_tooltip_follows_the_size(self, qapp):
        label = self.make(height=27, text=self.SENTENCE)
        label.show()  # a hidden widget is not sent its resize events
        qapp.processEvents()
        assert label.toolTip() == self.SENTENCE
        label.resize(200, 400)
        qapp.processEvents()
        assert label.toolTip() == ""

    def test_a_word_longer_than_the_width_is_broken_rather_than_overflowing(self, qapp):
        path = "/Users/someone/Music/" + "a" * 120 + "/Failed downloads.txt"
        label = self.make(height=400, text=path)
        lines = label._wrapped()
        assert len(lines) > 1
        assert all(label.fontMetrics().horizontalAdvance(line) <= 200 for line in lines)

    def test_markup_is_never_rendered(self, qapp):
        label = self.make(height=27, text="<b>bold</b> " + self.SENTENCE * 3)
        assert label.textFormat() == Qt.TextFormat.PlainText
        assert "&lt;b&gt;" in label.toolTip()

    def test_the_os_theme_cannot_recolour_it(self, qapp, hostile_palette):
        def look():
            label = self.make(height=120, text=self.SENTENCE)
            return label.grab().toImage()

        before = look()
        hostile_palette()
        assert look() == before


class TestElidedLabel:
    def test_text_that_does_not_fit_keeps_its_full_value_and_gains_a_tooltip(self, qapp):
        label = ui.ElidedLabel(ui.ui_font(14))
        label.resize(120, 24)
        label.setText(LONG)
        assert label.is_elided()
        assert label.text() == LONG
        assert label.toolTip() == LONG

    def test_text_that_fits_has_no_tooltip(self, qapp):
        label = ui.ElidedLabel(ui.ui_font(14))
        label.resize(400, 24)
        label.setText("Blinding Lights")
        assert not label.is_elided()
        assert label.toolTip() == ""

    def test_the_tooltip_follows_the_width(self, qapp):
        label = ui.ElidedLabel(ui.ui_font(14))
        label.setText("Blinding Lights")
        label.show()  # a hidden widget is not sent its resize events
        label.resize(40, 24)
        qapp.processEvents()
        assert label.toolTip() == "Blinding Lights"
        label.resize(400, 24)
        qapp.processEvents()
        assert label.toolTip() == ""

    def test_the_text_never_asks_for_width(self, qapp):
        """A long title must not be able to widen the panel it sits in."""
        label = ui.ElidedLabel(ui.ui_font(14))
        label.setText(LONG)
        assert label.sizeHint().width() == 0
        assert label.minimumSizeHint().width() == 0
        assert label.sizeHint().height() >= label.fontMetrics().height()

    def test_markup_is_never_rendered(self, qapp):
        label = ui.ElidedLabel(ui.ui_font(14))
        label.resize(40, 24)
        label.setText("<b>Blinding</b> <img src=x>")
        assert label.textFormat() == Qt.TextFormat.PlainText
        assert label.text() == "<b>Blinding</b> <img src=x>"
        assert "&lt;b&gt;" in label.toolTip()


class TestProgressLine:
    @staticmethod
    def _row(line: ui.ProgressLine) -> list[QColor]:
        image = line.grab().toImage()
        y = image.height() // 2
        return [QColor(image.pixel(x, y)) for x in range(image.width())]

    def test_nothing_is_filled_at_zero(self, qapp):
        line = ui.ProgressLine()
        line.resize(200, 4)
        assert not any(is_green(c) for c in self._row(line))

    def test_half_way_fills_the_left_half(self, qapp):
        line = ui.ProgressLine()
        line.resize(200, 4)
        line.setValue(50)
        row = self._row(line)
        ratio = len(row) / 200
        assert is_green(row[int(20 * ratio)])
        assert is_green(row[int(90 * ratio)])
        assert not is_green(row[int(110 * ratio)])
        assert not is_green(row[int(190 * ratio)])

    def test_the_first_percent_is_visible(self, qapp):
        line = ui.ProgressLine()
        line.resize(200, 4)
        line.setValue(1)
        assert any(is_green(c) for c in self._row(line))

    def test_an_empty_range_does_not_divide_by_zero(self, qapp):
        line = ui.ProgressLine()
        line.resize(200, 4)
        line.setRange(0, 0)
        assert not any(is_green(c) for c in self._row(line))


class TestCheckBox:
    def test_it_is_wide_enough_for_its_text_in_any_font(self, qapp):
        box = ui.CheckBox()
        box.setText("Add Meta Tags")
        needed = ui.CheckBox.BOX + ui.CheckBox.GAP + 2 * ui.CheckBox.PAD
        needed += box.fontMetrics().horizontalAdvance("Add Meta Tags")
        assert box.sizeHint().width() >= needed
        assert box.minimumSizeHint() == box.sizeHint()

    def test_a_click_on_the_label_toggles_it(self, qapp):
        box = ui.CheckBox()
        box.setText("Show Preview")
        box.resize(box.sizeHint())
        on_the_text = QPoint(box.width() - 4, box.height() // 2)
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=on_the_text)
        assert box.isChecked()
        QTest.mouseClick(box, Qt.MouseButton.LeftButton, pos=on_the_text)
        assert not box.isChecked()

    @pytest.mark.parametrize("checked", [False, True])
    def test_the_os_theme_cannot_recolour_it(self, qapp, hostile_palette, checked):
        def look():
            box = ui.CheckBox()
            box.setText("Show Preview")
            box.setChecked(checked)
            box.resize(box.sizeHint())
            return box.grab().toImage()

        before = look()
        hostile_palette()
        assert look() == before

    def test_tabbing_to_it_shows_a_ring_and_clicking_it_does_not(self, qapp):
        from PyQt6.QtCore import QEvent
        from PyQt6.QtGui import QFocusEvent

        box = ui.CheckBox()
        box.setText("Show Preview")
        box.resize(box.sizeHint())
        plain = box.grab().toImage()
        qapp.sendEvent(box, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason))
        assert box.grab().toImage() == plain
        qapp.sendEvent(box, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
        assert box.grab().toImage() != plain
        qapp.sendEvent(box, QFocusEvent(QEvent.Type.FocusOut, Qt.FocusReason.TabFocusReason))
        assert box.grab().toImage() == plain

    def test_checked_and_unchecked_look_different(self, qapp):
        box = ui.CheckBox()
        box.setText("Show Preview")
        box.resize(box.sizeHint())
        off = box.grab().toImage()
        box.setChecked(True)
        assert box.grab().toImage() != off


class TestGearButton:
    @staticmethod
    def _colours(gear: ui.GearButton) -> list[QColor]:
        image = gear.grab().toImage()
        return [
            QColor(image.pixel(x, y)) for x in range(image.width()) for y in range(image.height())
        ]

    @staticmethod
    def _is_navy(colour: QColor) -> bool:
        return colour.blue() > 120 and colour.red() < 60 and colour.green() < 60

    @staticmethod
    def _is_yellow(colour: QColor) -> bool:
        return colour.red() > 220 and colour.green() > 190 and colour.blue() < 80

    def test_the_gear_is_drawn_so_no_font_has_to_carry_it(self, qapp):
        gear = ui.GearButton()
        gear.resize(20, 20)
        assert gear.text() == ""
        assert gear.accessibleName() == "Settings"
        assert any(self._is_navy(c) for c in self._colours(gear))

    def test_hovering_turns_it_the_hover_colour(self, qapp, monkeypatch):
        gear = ui.GearButton()
        gear.resize(20, 20)
        monkeypatch.setattr(gear, "underMouse", lambda: True)
        colours = self._colours(gear)
        assert any(self._is_yellow(c) for c in colours)
        assert not any(self._is_navy(c) for c in colours)

    def test_it_has_a_hole_in_the_middle(self, qapp):
        gear = ui.GearButton()
        gear.resize(40, 40)
        image = gear.grab().toImage()
        centre = QColor(image.pixel(image.width() // 2, image.height() // 2))
        assert not self._is_navy(centre)


class TestTag:
    def test_it_is_sized_by_its_text_and_shows_it_as_typed(self, qapp):
        tag = ui.Tag(ui.ui_font(13))
        tag.setText("2020")
        assert tag.textFormat() == Qt.TextFormat.PlainText
        assert tag.sizeHint().width() > tag.fontMetrics().horizontalAdvance("2020")
        assert tag.sizeHint().height() > tag.fontMetrics().height()

    def test_the_pill_darkens_what_is_behind_the_text(self, qapp):
        """That tint is what keeps white text readable at the light end of the gradient."""
        backdrop = QWidget()
        backdrop.setStyleSheet("background: #50d6ff")
        backdrop.resize(120, 40)
        tag = ui.Tag(ui.ui_font(13), backdrop)
        tag.setText("2020")
        tag.setGeometry(10, 10, tag.sizeHint().width(), tag.sizeHint().height())
        shown = backdrop.grab().toImage()
        ratio = shown.width() / 120
        beside = QColor(shown.pixel(int(4 * ratio), int(20 * ratio)))
        inside = QColor(shown.pixel(int(13 * ratio), int(20 * ratio)))  # left of the text
        assert inside.lightness() < beside.lightness() - 20


class TestCoverArt:
    def test_it_starts_as_an_empty_sleeve(self, qapp):
        cover = ui.CoverArt()
        cover.resize(100, 100)
        assert not cover.has_image()
        assert not cover.grab().isNull()  # the sleeve paints without art

    @pytest.mark.parametrize("nothing", [None, QImage()])
    def test_no_image_and_a_broken_image_both_mean_the_sleeve(self, qapp, nothing):
        cover = ui.CoverArt()
        cover.set_image(solid("#ff0000"))
        assert cover.has_image()
        cover.set_image(nothing)
        assert not cover.has_image()

    def test_wide_art_is_cropped_to_its_middle_not_squashed(self, qapp):
        thirds = QImage(300, 100, QImage.Format.Format_RGB32)
        painter = QPainter(thirds)
        for index, colour in enumerate(("#ff0000", "#00ff00", "#0000ff")):
            painter.fillRect(index * 100, 0, 100, 100, QColor(colour))
        painter.end()
        cover = ui.CoverArt()
        cover.resize(100, 100)
        cover.set_image(thirds)
        shown = cover.grab().toImage()
        ratio = shown.width() / 100
        for x in (20, 50, 80):  # squashed, the left would be red and the right blue
            colour = QColor(shown.pixel(int(x * ratio), int(50 * ratio)))
            assert (colour.red(), colour.blue()) < (60, 60) and colour.green() > 200

    def test_the_corners_are_rounded_off(self, qapp):
        cover = ui.CoverArt()
        cover.resize(100, 100)
        cover.set_image(solid("#ff0000"))
        shown = cover.grab().toImage()
        centre = QColor(shown.pixel(shown.width() // 2, shown.height() // 2))
        corner = QColor(shown.pixel(0, 0))
        assert centre.red() > 240 and centre.green() < 30
        assert corner != centre

    def test_the_art_is_refitted_when_the_size_changes(self, qapp):
        cover = ui.CoverArt()
        cover.resize(100, 100)
        cover.set_image(solid("#ff0000"))
        cover.grab()
        cover.resize(60, 60)
        ratio = cover.devicePixelRatioF()
        assert cover._fit().size() == QSize(round(60 * ratio), round(60 * ratio))


class TestPreviewPanel:
    def test_it_starts_shut_and_says_what_to_do(self, stage):
        _parent, _card, _line, panel = stage
        assert not panel.is_open()
        assert panel.width() == 0
        assert panel._title.text() == ui.PreviewPanel.EMPTY_TITLE
        assert panel._artist.text() == ui.PreviewPanel.EMPTY_HINT
        assert panel._year.isHidden()
        assert panel.wanted_cover() == ""

    def test_it_hangs_off_the_card_it_is_given(self, stage):
        """Its place comes from the card, so the two cannot drift apart in two files."""
        _parent, card, _line, panel = stage
        assert panel.x() == card.x() + card.width() - ui.PreviewPanel.TUCK
        assert panel.y() == card.y() + 10
        assert panel.height() == card.height() - 20

    @pytest.mark.parametrize(("ratio", "shadow"), [(0.75, False), (1.0, True), (1.5, True)])
    def test_it_has_a_shadow_only_where_qt_draws_one_clean(self, qapp, monkeypatch, ratio, shadow):
        """Below a pixel ratio of 1 the shadow comes out as a jagged line of other colours."""
        monkeypatch.setattr(ui.PreviewPanel, "devicePixelRatioF", lambda _self: ratio)
        _parent, _card, _line, panel = build_stage()
        assert (panel.graphicsEffect() is not None) == shadow

    def test_its_progress_line_is_level_with_the_cards(self, stage):
        parent, _card, line, panel = stage
        mine = panel._progress.mapTo(parent, QPoint(0, 0)).y()
        theirs = line.mapTo(parent, QPoint(0, 0)).y()
        assert mine == theirs
        assert panel._progress.height() == line.height()

    def test_art_and_text_share_one_left_and_one_right_edge(self, stage):
        _parent, _card, _line, panel = stage
        cover, title, progress = (
            panel._cover.geometry(),
            panel._title.geometry(),
            panel._progress.geometry(),
        )
        assert cover.left() == title.left() == progress.left()
        assert cover.right() == title.right() == progress.right()
        assert cover.width() == cover.height()

    def test_the_contents_are_not_squeezed_while_the_drawer_is_shut(self, stage):
        _parent, _card, _line, panel = stage
        assert panel.width() == 0
        assert panel._body.width() == ui.PreviewPanel.OPEN_WIDTH
        assert panel._cover.width() > 200

    def test_a_track_fills_title_artists_and_year(self, stage):
        _parent, _card, _line, panel = stage
        panel.show_track("Blinding Lights", "The Weeknd", "2020-03-20", COVER_A)
        assert panel._title.text() == "Blinding Lights"
        assert panel._artist.text() == "The Weeknd"
        assert panel._year.text() == "2020"
        assert not panel._year.isHidden()
        assert panel._year.toolTip() == "Released 2020-03-20"

    def test_a_bare_year_has_no_tooltip_to_add(self, stage):
        _parent, _card, _line, panel = stage
        panel.show_track("T", "A", "2020")
        assert panel._year.text() == "2020"
        assert panel._year.toolTip() == ""

    @pytest.mark.parametrize("date", ["", "unknown", "20<b>"])
    def test_an_unusable_date_hides_the_year(self, stage, date):
        _parent, _card, _line, panel = stage
        panel.show_track("T", "A", "2020")
        panel.show_track("T", "A", date)
        assert panel._year.isHidden()
        assert panel._year.text() == ""

    def test_names_are_shown_as_typed(self, stage):
        _parent, _card, _line, panel = stage
        panel.show_track("<i>T</i>", "<b>A</b>, B", "2020")
        assert panel._title.text() == "<i>T</i>"
        assert panel._artist.text() == "<b>A</b>, B"
        for label in (panel._title, panel._artist, panel._year):
            assert label.textFormat() == Qt.TextFormat.PlainText

    def test_a_long_title_is_cut_with_its_full_text_on_hover(self, stage):
        _parent, _card, _line, panel = stage
        panel.show_track(LONG, "Pink Floyd", "1969")
        assert panel._title.is_elided()
        assert panel._title.toolTip() == LONG
        assert panel._body.width() == ui.PreviewPanel.OPEN_WIDTH

    def test_art_arrives_for_the_track_on_show(self, stage):
        _parent, _card, _line, panel = stage
        panel.show_track("T", "A", "2020", COVER_A)
        assert panel.wanted_cover() == COVER_A
        panel.show_cover(COVER_A, solid("#ff0000"))
        assert panel._cover.has_image()
        assert panel.wanted_cover() == ""

    def test_late_art_for_an_earlier_track_is_dropped(self, stage):
        _parent, _card, _line, panel = stage
        panel.show_track("First", "A", "2020", COVER_A)
        panel.show_track("Second", "A", "2020", COVER_B)
        panel.show_cover(COVER_A, solid("#ff0000"))
        assert not panel._cover.has_image()
        assert panel.wanted_cover() == COVER_B

    def test_the_next_track_takes_the_previous_art_down(self, stage):
        _parent, _card, _line, panel = stage
        panel.show_track("First", "A", "2020", COVER_A)
        panel.show_cover(COVER_A, solid("#ff0000"))
        panel.show_track("Second", "A", "2020", COVER_B)
        assert not panel._cover.has_image()

    def test_a_track_without_art_does_not_keep_the_previous_art(self, stage):
        _parent, _card, _line, panel = stage
        panel.show_track("First", "A", "2020", COVER_A)
        panel.show_cover(COVER_A, solid("#ff0000"))
        panel.show_track("Second", "A", "2020", "")
        assert not panel._cover.has_image()
        assert panel.wanted_cover() == ""

    def test_tracks_sharing_one_cover_keep_it_up(self, stage):
        """Every track of an album carries the same art; it must not blink between them."""
        _parent, _card, _line, panel = stage
        panel.show_track("First", "A", "2020", COVER_A)
        panel.show_cover(COVER_A, solid("#ff0000"))
        panel.show_track("Second", "A", "2020", COVER_A)
        assert panel._cover.has_image()
        assert panel.wanted_cover() == ""

    def test_art_with_no_url_is_ignored(self, stage):
        _parent, _card, _line, panel = stage
        panel.show_cover("", solid("#ff0000"))
        assert not panel._cover.has_image()

    def test_the_shadow_is_only_under_real_art(self, stage):
        """An empty sleeve is a recess; a shadow under it would show through the glass."""
        _parent, _card, _line, panel = stage
        panel.resize(ui.PreviewPanel.OPEN_WIDTH, panel.height())
        below = QPoint(panel._cover.geometry().center().x(), panel._cover.geometry().bottom() + 6)

        def under_the_cover() -> QColor:
            image = panel._body.grab().toImage()
            ratio = image.width() / panel._body.width()
            return QColor(image.pixel(int(below.x() * ratio), int(below.y() * ratio)))

        empty = under_the_cover()
        panel.show_track("T", "A", "2020", COVER_A)
        panel.show_cover(COVER_A, solid("#ff0000"))
        assert under_the_cover().lightness() < empty.lightness()

    def test_progress_reaches_the_line(self, stage):
        _parent, _card, _line, panel = stage
        panel.set_progress(44)
        assert panel._progress.value() == 44

    def test_opening_and_shutting_animate_to_the_right_size(self, stage):
        _parent, _card, _line, panel = stage
        panel.set_open(True)
        assert panel.is_open()
        assert panel._animation.endValue() == QSize(ui.PreviewPanel.OPEN_WIDTH, panel.height())
        panel.set_open(False)
        assert not panel.is_open()
        assert panel._animation.endValue() == QSize(0, panel.height())

    def test_the_drawer_reaches_full_width(self, stage):
        _parent, _card, _line, panel = stage
        panel.set_open(True)
        QTest.qWait(panel._animation.duration() + 150)
        assert panel.width() == ui.PreviewPanel.OPEN_WIDTH

    def test_a_style_with_animations_off_gets_no_animation(self, stage, monkeypatch):
        _parent, _card, _line, panel = stage

        class Still:
            @staticmethod
            def styleHint(*_args):
                return 0

        monkeypatch.setattr(panel, "style", lambda: Still)
        panel.set_open(True)
        assert panel.width() == ui.PreviewPanel.OPEN_WIDTH
        panel.set_open(False)
        assert panel.width() == 0

    def test_the_os_theme_cannot_recolour_it(self, qapp, hostile_palette):
        def look():
            _parent, _card, _line, panel = build_stage()
            panel.show_track("Blinding Lights", "The Weeknd", "2020-03-20", COVER_A)
            panel.set_progress(44)
            return panel._body.grab().toImage()

        before = look()
        hostile_palette()
        assert look() == before
