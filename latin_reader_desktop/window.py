"""The single window: text, Play/Pause, Stop, voice settings, and the voice-model menu."""

from __future__ import annotations

import logging
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSettings, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QColor, QFont, QKeySequence, QPalette, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from latin_reader_desktop.engine import PAUSED, PLAYING, STOPPED, Engine
from latin_reader_desktop.model_locator import (
    VoiceModel,
    application_support_dir,
    config_path_for,
    display_path,
    resolve_voice,
    running_from_source,
    source_repo_root,
    voice_at,
)
from latin_reader_desktop.noise_filter import apply_noise_removal
from latin_reader_desktop.player import play_pcm
from latin_reader_desktop.sentences import (
    Sentence,
    python_index_to_qstring,
    qstring_index_to_python,
    sentence_index_at,
    shift_anchor,
    split_sentences,
)
from latin_reader_desktop.synthesizer import PiperSynthesizer
from latin_reader_desktop.voice_settings import (
    COMMA_PAUSE_MAX,
    NOISE_SCALE_MAX,
    NOISE_W_MAX,
    SENTENCE_PAUSE_MAX,
    SPEED_SLIDER_MAX,
    ModelVoiceDefaults,
    QtSettingsStore,
    VoicePreferences,
    fallback_model_defaults,
    format_amount,
    format_seconds,
    format_speed,
    length_scale_to_slider,
    model_defaults_from_path,
    slider_to_length_scale,
    slider_to_unit,
    unit_to_slider,
)

log = logging.getLogger(__name__)


class LatinTextEdit(QPlainTextEdit):
    """Editor that reports a click without taking over paste, selection, or typing."""

    clicked = Signal(int, bool)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.textCursor().position(), self.textCursor().hasSelection())


class _Signals(QObject):
    sentence = Signal(int)
    state = Signal(str)
    error = Signal(str)
    finished = Signal()
    model_ready = Signal()
    load_failed = Signal(str)


class _Bridge:
    """Engine callbacks from the playback thread, delivered as Qt signals."""

    def __init__(self, signals: _Signals) -> None:
        self._signals = signals

    def sentence(self, index: int) -> None:
        self._signals.sentence.emit(index)

    def state(self, name: str) -> None:
        self._signals.state.emit(name)

    def error(self, message: str) -> None:
        self._signals.error.emit(message)

    def finished(self) -> None:
        self._signals.finished.emit()


class _Settings:
    """Remember the chosen ``.onnx`` path. QSettings stores it outside the repo."""

    def __init__(self) -> None:
        self._settings = QSettings("LatinReader", "LatinReader")

    def model_path(self) -> Path | None:
        value = self._settings.value("model_path", "")
        if value is None or str(value).strip() == "":
            return None
        return Path(str(value))

    def set_model_path(self, path: str) -> None:
        self._settings.setValue("model_path", path)
        self._settings.sync()

    def prompted(self) -> bool:
        value = self._settings.value("prompted_for_model", False)
        if isinstance(value, bool):
            return value
        return str(value).lower() in {"true", "1", "yes"}

    def set_prompted(self) -> None:
        self._settings.setValue("prompted_for_model", True)
        self._settings.sync()

    @property
    def qt(self):
        """The underlying QSettings object. Voice sliders share this file."""
        return self._settings


class VoiceSettingsPanel(QWidget):
    """Five sliders, a noise-removal checkbox, and a reset button. Hidden until opened."""

    changed = Signal()

    def __init__(self, preferences: VoicePreferences) -> None:
        super().__init__()
        self._preferences = preferences
        self._syncing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 0, 0, 0)
        layout.setSpacing(4)

        self.speed_slider, self.speed_value = self._add_slider(
            layout,
            "Speed",
            "How fast the voice reads. Left is slower, right is faster. 100% is the normal pace.",
            0,
            SPEED_SLIDER_MAX,
            self._on_speed,
            ends=("Slower", "Faster"),
        )
        self.expressiveness_slider, self.expressiveness_value = self._add_slider(
            layout,
            "Expressiveness",
            "How much the tone of the voice varies. Higher is more varied.",
            0,
            120,
            self._on_expressiveness,
        )
        self.rhythm_slider, self.rhythm_value = self._add_slider(
            layout,
            "Rhythm variation",
            "How much the timing of the words varies. Higher is less even.",
            0,
            150,
            self._on_rhythm,
        )
        self.comma_slider, self.comma_value = self._add_slider(
            layout,
            "Comma pause",
            "Silence after a comma. Zero reads the sentence straight through.",
            0,
            100,
            self._on_comma,
        )
        self.sentence_slider, self.sentence_value = self._add_slider(
            layout,
            "Sentence pause",
            "Silence after each sentence.",
            0,
            200,
            self._on_sentence,
        )
        self.noise_checkbox = QCheckBox("Noise removal")
        self.noise_checkbox.setToolTip(
            "Clean each sentence with DeepFilterNet before it plays. "
            "The audio is resampled to 48 kHz, which DeepFilterNet expects, "
            "and the level is limited so it does not clip. "
            "Turn this off to hear the voice unchanged. "
            "If deep-filter is not installed, the voice still plays."
        )
        self.noise_checkbox.setAccessibleName("Noise removal")
        self.noise_checkbox.toggled.connect(self._on_noise)
        layout.addWidget(self.noise_checkbox)
        self.reset_button = QPushButton("Reset to defaults")
        self.reset_button.setToolTip(
            "Speed 100%, comma pause 0.25 seconds, sentence pause 0.6 seconds, "
            "the voice file's own expressiveness and rhythm, and noise removal on."
        )
        self.reset_button.clicked.connect(self._on_reset)
        layout.addWidget(self.reset_button, alignment=Qt.AlignmentFlag.AlignLeft)
        self.sync()

    def sync(self) -> None:
        """Show the saved values. Does not count as the user moving a slider."""
        voice = self._preferences.resolved()
        self._syncing = True
        try:
            self._show(
                self.speed_slider,
                self.speed_value,
                length_scale_to_slider(voice.length_scale),
                format_speed(voice.length_scale),
            )
            self._show(
                self.expressiveness_slider,
                self.expressiveness_value,
                unit_to_slider(voice.noise_scale, NOISE_SCALE_MAX, 120),
                format_amount(voice.noise_scale),
            )
            self._show(
                self.rhythm_slider,
                self.rhythm_value,
                unit_to_slider(voice.noise_w_scale, NOISE_W_MAX, 150),
                format_amount(voice.noise_w_scale),
            )
            self._show(
                self.comma_slider,
                self.comma_value,
                unit_to_slider(voice.comma_pause, COMMA_PAUSE_MAX, 100),
                format_seconds(voice.comma_pause),
            )
            self._show(
                self.sentence_slider,
                self.sentence_value,
                unit_to_slider(voice.sentence_pause, SENTENCE_PAUSE_MAX, 200),
                format_seconds(voice.sentence_pause),
            )
            self.noise_checkbox.blockSignals(True)
            self.noise_checkbox.setChecked(voice.noise_removal)
            self.noise_checkbox.blockSignals(False)
        finally:
            self._syncing = False

    def _add_slider(
        self,
        layout: QVBoxLayout,
        title: str,
        tooltip: str,
        minimum: int,
        maximum: int,
        handler,
        ends: tuple[str, str] | None = None,
    ) -> tuple[QSlider, QLabel]:
        header = QHBoxLayout()
        name = QLabel(title)
        value = QLabel()
        value.setMinimumWidth(72)
        value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(name)
        header.addStretch(1)
        header.addWidget(value)
        layout.addLayout(header)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(minimum, maximum)
        slider.setToolTip(tooltip)
        slider.setAccessibleName(title)
        if ends is None:
            layout.addWidget(slider)
        else:
            row = QHBoxLayout()
            left = QLabel(ends[0])
            right = QLabel(ends[1])
            left.setToolTip(tooltip)
            right.setToolTip(tooltip)
            row.addWidget(left)
            row.addWidget(slider, stretch=1)
            row.addWidget(right)
            layout.addLayout(row)
        slider.valueChanged.connect(handler)
        return slider, value

    def _show(self, slider: QSlider, label: QLabel, position: int, text: str) -> None:
        slider.blockSignals(True)
        slider.setValue(position)
        slider.blockSignals(False)
        label.setText(text)

    def _on_speed(self, slider_value: int) -> None:
        if self._syncing:
            return
        self._preferences.set_length_scale(slider_to_length_scale(slider_value))
        self.speed_value.setText(format_speed(self._preferences.resolved().length_scale))
        self.changed.emit()

    def _on_expressiveness(self, slider_value: int) -> None:
        if self._syncing:
            return
        self._preferences.set_noise_scale(slider_to_unit(slider_value, NOISE_SCALE_MAX, 120))
        self.expressiveness_value.setText(format_amount(self._preferences.resolved().noise_scale))
        self.changed.emit()

    def _on_rhythm(self, slider_value: int) -> None:
        if self._syncing:
            return
        self._preferences.set_noise_w_scale(slider_to_unit(slider_value, NOISE_W_MAX, 150))
        self.rhythm_value.setText(format_amount(self._preferences.resolved().noise_w_scale))
        self.changed.emit()

    def _on_comma(self, slider_value: int) -> None:
        if self._syncing:
            return
        self._preferences.set_comma_pause(slider_to_unit(slider_value, COMMA_PAUSE_MAX, 100))
        self.comma_value.setText(format_seconds(self._preferences.resolved().comma_pause))
        self.changed.emit()

    def _on_sentence(self, slider_value: int) -> None:
        if self._syncing:
            return
        self._preferences.set_sentence_pause(slider_to_unit(slider_value, SENTENCE_PAUSE_MAX, 200))
        self.sentence_value.setText(format_seconds(self._preferences.resolved().sentence_pause))
        self.changed.emit()

    def _on_noise(self, checked: bool) -> None:
        if self._syncing:
            return
        self._preferences.set_noise_removal(bool(checked))
        self.changed.emit()

    def _on_reset(self) -> None:
        self._preferences.reset()
        self.sync()
        self.changed.emit()


class MainWindow(QMainWindow):
    """Paste Latin, press Play, and the highlighted sentence is read aloud.

    While the audio is stopped, the text box is a normal editor: the caret,
    selection, and paste behave as usual. A click (without dragging a
    selection) also sets the sentence Play will start from, and the highlight
    shows that sentence. The caret stays where the click landed.

    While audio is playing or paused, the box is read-only. A click jumps
    playback to that sentence and the caret moves to the start of it. Pause
    keeps the position inside the sentence. Stop discards that position and
    the next Play starts the same sentence over.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Latin Reader")
        self.resize(860, 640)
        self.setMinimumSize(640, 480)

        self._settings = _Settings()
        self._preferences = VoicePreferences(
            QtSettingsStore(self._settings.qt),
            self._model_voice_defaults(),
        )
        self._signals = _Signals()
        self._engine = Engine(self._synthesize, play_pcm, _Bridge(self._signals))
        self._synth: PiperSynthesizer | None = None
        self._sentences: list[Sentence] = []
        self._play_index = 0
        self._anchor = 0
        self._last_text = ""
        self._loading = False
        self._closing = False
        self._play_when_ready = False

        self.editor = LatinTextEdit()
        self.editor.setPlaceholderText(
            "Paste Latin here. For example: Vīvāmus, mea Lesbia, atque amēmus."
        )
        self.editor.setAccessibleName("Latin text")
        self.editor.document().setDocumentMargin(16)
        font = QFont()
        font.setPointSize(20)
        font.setFamilies(["Palatino", "Times New Roman", "Georgia", "DejaVu Serif", "serif"])
        self.editor.setFont(font)
        self.editor.clicked.connect(self._on_click)
        self.editor.textChanged.connect(self._on_text_changed)

        self.play_button = QPushButton("Play")
        self.play_button.setMinimumHeight(40)
        self.play_button.setMinimumWidth(120)
        self.play_button.setToolTip("Read from the highlighted sentence. Press again to pause.")
        self.play_button.setAccessibleName("Play or pause")
        self.play_button.clicked.connect(self._on_play_pause)

        self.stop_button = QPushButton("Stop")
        self.stop_button.setMinimumHeight(40)
        self.stop_button.setMinimumWidth(120)
        self.stop_button.setToolTip("Stop and go back to the start of this sentence.")
        self.stop_button.setAccessibleName("Stop")
        self.stop_button.clicked.connect(self._on_stop_clicked)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(self.play_button)
        controls.addWidget(self.stop_button)
        controls.addStretch(1)

        self.voice_settings_panel = VoiceSettingsPanel(self._preferences)
        self.voice_settings_button = QToolButton()
        self.voice_settings_button.setText("Voice settings")
        self.voice_settings_button.setCheckable(True)
        self.voice_settings_button.setChecked(False)
        self.voice_settings_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.voice_settings_button.setArrowType(Qt.ArrowType.RightArrow)
        self.voice_settings_button.setAutoRaise(True)
        self.voice_settings_button.setToolTip(
            "Speed, pauses, how varied the voice sounds, and noise removal."
        )
        self.voice_settings_button.toggled.connect(self._on_voice_toggle)
        self.voice_settings_panel.setVisible(False)
        self.voice_settings_panel.changed.connect(self._on_voice_settings_changed)
        self._invalidate_timer = QTimer(self)
        self._invalidate_timer.setSingleShot(True)
        self._invalidate_timer.setInterval(150)
        self._invalidate_timer.timeout.connect(self._engine.invalidate_lookahead)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 16, 16, 12)
        layout.setSpacing(10)
        layout.addLayout(controls)
        layout.addWidget(self.editor, stretch=1)
        layout.addWidget(self.voice_settings_button)
        layout.addWidget(self.voice_settings_panel)
        self.setCentralWidget(central)

        self._voice_label = QLabel("No voice model")
        self._voice_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.statusBar().addPermanentWidget(self._voice_label)
        self._build_menus()
        self._connect_signals()
        self._refresh_voice_label()
        QTimer.singleShot(0, self._maybe_prompt_for_model)
        self.editor.setFocus()

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._closing = True
        self._engine.shutdown()
        super().closeEvent(event)

    def _build_menus(self) -> None:
        playback = self.menuBar().addMenu("Playback")
        play_action = QAction("Play / Pause", self)
        play_action.setShortcut(QKeySequence("Ctrl+Return"))
        play_action.triggered.connect(self._on_play_pause)
        stop_action = QAction("Stop", self)
        stop_action.setShortcut(QKeySequence("Ctrl+."))
        stop_action.triggered.connect(self._on_stop_clicked)
        playback.addAction(play_action)
        playback.addAction(stop_action)

        voice = self.menuBar().addMenu("Voice")
        self.noise_action = QAction("Noise removal", self)
        self.noise_action.setCheckable(True)
        self.noise_action.setChecked(self._preferences.resolved().noise_removal)
        self.noise_action.setToolTip(
            "Clean each sentence with DeepFilterNet before it plays. "
            "The same switch is in Voice settings."
        )
        self.noise_action.setStatusTip(self.noise_action.toolTip())
        self.noise_action.toggled.connect(self._on_noise_menu)
        choose = QAction("Choose voice model…", self)
        choose.triggered.connect(self._choose_model)
        where = QAction("Where is the voice?", self)
        where.triggered.connect(self._show_voice_help)
        voice.addAction(self.noise_action)
        voice.addSeparator()
        voice.addAction(choose)
        voice.addAction(where)

    def _connect_signals(self) -> None:
        queued = Qt.ConnectionType.QueuedConnection
        self._signals.sentence.connect(self._on_sentence, queued)
        self._signals.state.connect(self._on_state, queued)
        self._signals.error.connect(self._on_error, queued)
        self._signals.finished.connect(self._on_finished, queued)
        self._signals.model_ready.connect(self._on_model_ready, queued)
        self._signals.load_failed.connect(self._on_load_failed, queued)

    def _synthesize(self, text: str):
        synth = self._synth
        if synth is None:
            raise RuntimeError("No voice is loaded. Use Voice → Choose voice model…")
        voice = self._preferences.resolved()
        samples, sample_rate = synth.synthesize(text, voice)
        # The engine calls this on the synthesis worker, ahead of playback.
        return apply_noise_removal(samples, sample_rate, voice.noise_removal)

    def _on_noise_menu(self, checked: bool) -> None:
        checkbox = self.voice_settings_panel.noise_checkbox
        if checkbox.isChecked() != checked:
            checkbox.setChecked(checked)
            return
        self.voice_settings_panel._on_noise(checked)

    def _sync_noise_menu(self) -> None:
        action = getattr(self, "noise_action", None)
        if action is None:
            return
        action.blockSignals(True)
        action.setChecked(self._preferences.resolved().noise_removal)
        action.blockSignals(False)

    def _current_model(self) -> VoiceModel | None:
        return resolve_voice(
            repo_root=source_repo_root(),
            home=Path.home(),
            from_source=running_from_source(),
            remembered=self._settings.model_path(),
        )

    def _maybe_prompt_for_model(self) -> None:
        if self._closing or self._current_model() is not None or self._settings.prompted():
            return
        self._settings.set_prompted()
        QMessageBox.information(
            self,
            "Choose a voice",
            "Latin Reader needs a Piper voice before it can speak.\n\n"
            "Choose the file orberg.onnx. The file orberg.onnx.json has to be "
            "in the same folder.\n\n"
            "You can also copy both files into:\n"
            "~/Library/Application Support/LatinReader/\n"
            "or, when running from Terminal, into the project's models folder.",
        )
        self._choose_model()

    def _choose_model(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "Choose voice model",
            self._picker_start_dir(),
            "Piper voice (*.onnx)",
        )
        if not path:
            self._refresh_voice_label()
            return
        onnx = Path(path)
        picked = voice_at(onnx)
        if picked is None:
            expected = config_path_for(onnx)
            QMessageBox.warning(
                self,
                "Voice model",
                "That file needs its config next to it.\n\n"
                f"Expected:\n{expected}\n\n"
                "Put both files in the same folder, then choose the .onnx file again.",
            )
            return
        self._settings.set_model_path(str(onnx))
        winner = self._current_model()
        if self._synth is not None and (
            winner is None or winner.onnx.resolve() != self._synth.model_path.resolve()
        ):
            if self._engine.state != STOPPED:
                self._engine.stop()
            self._synth = None
        self._refresh_voice_label()
        if winner is not None and winner.onnx.resolve() != onnx.resolve():
            QMessageBox.information(
                self,
                "Voice model",
                "Saved the file you chose.\n\n"
                "Latin Reader is still using a voice it found earlier:\n"
                f"{display_path(winner.onnx)}\n\n"
                "It checks the project models folder first (when you run from Terminal), "
                "then Library/Application Support/LatinReader, then the file you chose. "
                "Remove the earlier file if you want to use the one you just picked.",
            )

    def _show_voice_help(self) -> None:
        model = self._current_model()
        found = display_path(model.onnx) if model is not None else "none yet"
        QMessageBox.information(
            self,
            "Voice model",
            "Latin Reader looks for orberg.onnx and orberg.onnx.json in this order:\n\n"
            "1. The models folder in this project, when you run from Terminal\n"
            "2. ~/Library/Application Support/LatinReader/\n"
            "3. The file you last chose with Choose voice model…\n\n"
            f"Using now: {found}\n\n"
            "The two files must sit side by side. The config file is named by adding "
            ".json to the model name, for example orberg.onnx.json.\n\n"
            "The double-clickable app does not look in the project folder, and it "
            "does not contain the voice.",
        )

    def _picker_start_dir(self) -> str:
        remembered = self._settings.model_path()
        if remembered is not None and remembered.parent.is_dir():
            return str(remembered.parent)
        support = application_support_dir(Path.home())
        if support.is_dir():
            return str(support)
        return str(Path.home())

    def _refresh_voice_label(self) -> None:
        model = self._current_model()
        defaults_changed = self._preferences.set_model_defaults(self._model_voice_defaults())
        if model is None:
            self._voice_label.setText("No voice model")
            self._voice_label.setToolTip(
                "Use Voice → Choose voice model… or copy orberg.onnx and "
                "orberg.onnx.json into ~/Library/Application Support/LatinReader/"
            )
        else:
            self._voice_label.setText(model.label)
            self._voice_label.setToolTip(display_path(model.onnx))
        if defaults_changed:
            self.voice_settings_panel.sync()

    def _model_voice_defaults(self) -> ModelVoiceDefaults:
        model = self._current_model()
        if model is None:
            return fallback_model_defaults()
        return model_defaults_from_path(model.config)

    def _on_voice_toggle(self, open_panel: bool) -> None:
        self.voice_settings_panel.setVisible(open_panel)
        self.voice_settings_button.setArrowType(
            Qt.ArrowType.DownArrow if open_panel else Qt.ArrowType.RightArrow
        )

    def _on_voice_settings_changed(self) -> None:
        """The sentence already playing keeps its audio. Later ones are made again."""
        self._sync_noise_menu()
        self._invalidate_timer.start()

    def _on_play_pause(self) -> None:
        if self._closing or self._loading:
            return
        state = self._engine.state
        if state == PLAYING:
            self._engine.pause()
            return
        if state == PAUSED:
            self._engine.play()
            return
        self._request_playback()

    def _request_playback(self) -> None:
        self._play_when_ready = True
        model = self._current_model()
        if model is None:
            self._choose_model()
            model = self._current_model()
            if model is None:
                self.statusBar().showMessage("No voice model yet.")
                return
        if self._synth is None or self._synth.model_path.resolve() != model.onnx.resolve():
            self._load_model_then_play(model)
            return
        self._start_from_stopped()

    def _load_model_then_play(self, model: VoiceModel) -> None:
        self._loading = True
        self.play_button.setEnabled(False)
        self.statusBar().showMessage("Loading voice…")

        def load() -> None:
            try:
                synth = PiperSynthesizer(model)
            except Exception as exc:
                log.exception("could not load voice")
                self._signals.load_failed.emit(str(exc) or exc.__class__.__name__)
                return
            self._synth = synth
            self._signals.model_ready.emit()

        threading.Thread(target=load, name="reader-load", daemon=True).start()

    def _on_model_ready(self) -> None:
        self._loading = False
        if self._closing or not self._play_when_ready:
            self.play_button.setEnabled(True)
            return
        self._refresh_voice_label()
        self._start_from_stopped()

    def _on_load_failed(self, message: str) -> None:
        self._loading = False
        self.play_button.setEnabled(True)
        if self._closing:
            return
        self._tell_error(message)

    def _start_from_stopped(self) -> None:
        self.play_button.setEnabled(True)
        text = self.editor.toPlainText()
        self._sentences = split_sentences(text)
        if not self._sentences:
            self.statusBar().showMessage("Nothing to read. Paste some Latin first.")
            return
        if self._play_index >= len(self._sentences):
            self._play_index = 0
        self._engine.prepare(self._sentences, self._play_index)
        self.statusBar().showMessage("Preparing speech…")
        self._engine.play()

    def _on_stop_clicked(self) -> None:
        self._play_when_ready = False
        if self._engine.state == STOPPED:
            self._show_sentence(self._play_index, move_caret=False)
            return
        self._engine.stop()
        self._show_sentence(self._play_index, move_caret=True)
        self.statusBar().showMessage("Stopped. Play starts this sentence from the beginning.")

    def _on_click(self, qt_position: int, had_selection: bool) -> None:
        if self._engine.state == STOPPED and had_selection:
            return
        text = self.editor.toPlainText()
        self._sentences = split_sentences(text)
        if not self._sentences:
            return
        position = qstring_index_to_python(text, qt_position)
        index = sentence_index_at(self._sentences, position)
        if self._engine.state == STOPPED:
            self._anchor = position
            self._play_index = index
            self._engine.prepare(self._sentences, index)
            self._show_sentence(index, move_caret=False)
            self.statusBar().showMessage(
                f"Play will start at sentence {index + 1} of {len(self._sentences)}."
            )
            return
        self._engine.seek(index)

    def _on_text_changed(self) -> None:
        new_text = self.editor.toPlainText()
        if self._engine.state != STOPPED:
            self._last_text = new_text
            return
        self._anchor = shift_anchor(self._last_text, new_text, self._anchor)
        self._last_text = new_text
        self._sentences = split_sentences(new_text)
        if not self._sentences:
            self._play_index = 0
            self.editor.setExtraSelections([])
            return
        self._play_index = sentence_index_at(self._sentences, self._anchor)
        self._show_sentence(self._play_index, move_caret=False)

    def _on_sentence(self, index: int) -> None:
        if self._closing:
            return
        self._play_index = index
        if self._sentences and 0 <= index < len(self._sentences):
            self._anchor = self._sentences[index].start
        move_caret = self._engine.state != STOPPED
        self._show_sentence(index, move_caret=move_caret)
        if self._sentences:
            prefix = "Paused — " if self._engine.state == PAUSED else ""
            self.statusBar().showMessage(
                f"{prefix}Sentence {index + 1} of {len(self._sentences)}"
            )

    def _on_state(self, name: str) -> None:
        if self._closing:
            return
        if name == PLAYING:
            self.editor.setReadOnly(True)
            self.play_button.setText("Pause")
            self.play_button.setEnabled(True)
        elif name == PAUSED:
            self.editor.setReadOnly(True)
            self.play_button.setText("Play")
            self.play_button.setEnabled(True)
            if self._sentences:
                self.statusBar().showMessage(
                    f"Paused on sentence {self._play_index + 1} of {len(self._sentences)}. "
                    "Play continues from here."
                )
        elif name == STOPPED:
            self.editor.setReadOnly(False)
            self.play_button.setText("Play")
            self.play_button.setEnabled(True)

    def _on_finished(self) -> None:
        if self._closing:
            return
        self._play_index = 0
        if self._sentences:
            self._anchor = self._sentences[0].start
        self._show_sentence(0, move_caret=True)
        self.statusBar().showMessage("Finished.")

    def _on_error(self, message: str) -> None:
        if self._closing:
            return
        self.play_button.setEnabled(True)
        self._tell_error(message)

    def _tell_error(self, message: str) -> None:
        log.error("%s", message)
        if len(message) > 700:
            message = message[:700] + "…"
        QMessageBox.warning(self, "Latin Reader", message)

    def _show_sentence(self, index: int, *, move_caret: bool) -> None:
        text = self.editor.toPlainText()
        if not self._sentences or index < 0 or index >= len(self._sentences):
            self.editor.setExtraSelections([])
            return
        sentence = self._sentences[index]
        qt_start = python_index_to_qstring(text, sentence.start)
        qt_end = python_index_to_qstring(text, sentence.end)
        cursor = QTextCursor(self.editor.document())
        cursor.setPosition(qt_start)
        cursor.setPosition(qt_end, QTextCursor.MoveMode.KeepAnchor)
        extra = QTextEdit.ExtraSelection()
        extra.cursor = cursor
        extra.format.setBackground(self._highlight_color())
        self.editor.setExtraSelections([extra])
        if move_caret:
            caret = QTextCursor(self.editor.document())
            caret.setPosition(qt_start)
            self.editor.setTextCursor(caret)
            self.editor.ensureCursorVisible()

    def _highlight_color(self) -> QColor:
        base = self.editor.palette().color(QPalette.ColorRole.Base)
        if base.lightness() < 128:
            return QColor(92, 78, 24)
        return QColor(255, 236, 153)
