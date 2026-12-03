import json
import os
import shutil
import subprocess
import tempfile
import threading
import wave
import gi
import numpy as np

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

CONFIG_FILE = os.path.expanduser("~/.echo_siren_pro_plus_profiles.json")

DEFAULT_PROFILES = [
    {
        "name": "Standart Sivil Savunma Sireni",
        "mode": "Yükselen-Alçalan (Wail)",
        "min_freq": 450.0,
        "max_freq": 1150.0,
        "speed": 0.4,
        "echo_type": "Stadyum Yankısı",
        "echo_delay": 0.35,
        "echo_decay": 0.55,
        "volume": 0.8
    },
    {
        "name": "Hızlı Müdahale (Yelp)",
        "mode": "Hızlı Dalgalı (Yelp)",
        "min_freq": 600.0,
        "max_freq": 1400.0,
        "speed": 2.8,
        "echo_type": "Kanyon Yankısı",
        "echo_delay": 0.50,
        "echo_decay": 0.65,
        "volume": 0.85
    },
    {
        "name": "Derin Tünel Yankılı Siren",
        "mode": "Yükselen-Alçalan (Wail)",
        "min_freq": 300.0,
        "max_freq": 900.0,
        "speed": 0.25,
        "echo_type": "Tünel Yankısı",
        "echo_delay": 0.22,
        "echo_decay": 0.72,
        "volume": 0.9
    }
]

ECHO_PRESETS = {
    "Yankı Yok": (0.0, 0.0),
    "Kısa Oda Yankısı": (0.12, 0.35),
    "Tünel Yankısı": (0.22, 0.70),
    "Stadyum Yankısı": (0.38, 0.55),
    "Kanyon Yankısı": (0.60, 0.65),
    "Özel Yankı Ayarı": (0.30, 0.50)
}

SIREN_MODES = [
    "Yükselen-Alçalan (Wail)",
    "Hızlı Dalgalı (Yelp)",
    "Sürekli Yükselen (Rising)",
    "Sürekli Alçalan (Falling)",
    "Çift Tonlu Acil Durum (Hi-Lo)"
]


class AudioEngine:
    def __init__(self):
        self.sample_rate = 44100
        self.running = False
        self.phase = 0.0
        self.lfo_phase = 0.0
        self.process = None
        self.thread = None
        self.lock = threading.Lock()

        self.mode = SIREN_MODES[0]
        self.min_freq = 450.0
        self.max_freq = 1150.0
        self.speed = 0.4
        self.echo_delay = 0.35
        self.echo_decay = 0.55
        self.volume = 0.8

        self.max_delay_samples = int(self.sample_rate * 2.0)
        self.delay_buffer = np.zeros(self.max_delay_samples, dtype=np.float32)
        self.write_index = 0

    def update_params(self, mode, min_freq, max_freq, speed, echo_delay, echo_decay, volume):
        with self.lock:
            self.mode = mode
            self.min_freq = float(min_freq)
            self.max_freq = float(max_freq)
            self.speed = float(speed)
            self.echo_delay = float(echo_delay)
            self.echo_decay = float(echo_decay)
            self.volume = float(volume)

    def _synthesize_block(self, frames, state_phase, state_lfo, delay_buf, write_idx, params):
        mode, min_f, max_f, spd, delay_sec, decay, vol = params

        lfo_step = 2.0 * np.pi * spd / self.sample_rate
        lfo_phases = state_lfo + np.arange(frames, dtype=np.float32) * lfo_step
        next_lfo = (state_lfo + frames * lfo_step) % (2.0 * np.pi)

        if mode == "Yükselen-Alçalan (Wail)":
            mod = 0.5 * (1.0 - np.cos(lfo_phases))
            freqs = min_f + (max_f - min_f) * mod
        elif mode == "Hızlı Dalgalı (Yelp)":
            mod = 0.5 * (1.0 + np.sin(lfo_phases))
            freqs = min_f + (max_f - min_f) * mod
        elif mode == "Sürekli Yükselen (Rising)":
            saw = (lfo_phases / (2.0 * np.pi)) % 1.0
            freqs = min_f + (max_f - min_f) * saw
        elif mode == "Sürekli Alçalan (Falling)":
            saw = 1.0 - ((lfo_phases / (2.0 * np.pi)) % 1.0)
            freqs = min_f + (max_f - min_f) * saw
        elif mode == "Çift Tonlu Acil Durum (Hi-Lo)":
            square = np.where(np.sin(lfo_phases) >= 0, 1.0, 0.0)
            freqs = min_f + (max_f - min_f) * square
        else:
            freqs = np.full(frames, min_f, dtype=np.float32)

        phase_increments = 2.0 * np.pi * freqs / self.sample_rate
        phases = state_phase + np.cumsum(phase_increments)
        next_phase = float(phases[-1] % (2.0 * np.pi))

        dry_signal = np.sin(phases) + 0.25 * np.sin(2.0 * phases)
        dry_signal = np.tanh(dry_signal * 1.2) * 0.6

        output = np.zeros(frames, dtype=np.float32)
        delay_samples = int(delay_sec * self.sample_rate)
        buf_len = len(delay_buf)

        if delay_samples > 0 and decay > 0.0:
            for i in range(frames):
                read_idx = (write_idx - delay_samples) % buf_len
                delayed_val = delay_buf[read_idx]
                mixed = dry_signal[i] + delayed_val * decay
                delay_buf[write_idx] = mixed
                write_idx = (write_idx + 1) % buf_len
                output[i] = mixed
        else:
            output = dry_signal

        output = np.clip(output * vol, -1.0, 1.0)
        pcm_data = (output * 32767.0).astype(np.int16)
        return pcm_data.tobytes(), next_phase, next_lfo, write_idx

    def _generate_chunk(self, frames):
        with self.lock:
            params = (
                self.mode,
                self.min_freq,
                self.max_freq,
                self.speed,
                self.echo_delay,
                self.echo_decay,
                self.volume
            )
        raw, self.phase, self.lfo_phase, self.write_index = self._synthesize_block(
            frames,
            self.phase,
            self.lfo_phase,
            self.delay_buffer,
            self.write_index,
            params
        )
        return raw

    def render_to_pcm(self, duration_sec):
        with self.lock:
            params = (
                self.mode,
                self.min_freq,
                self.max_freq,
                self.speed,
                self.echo_delay,
                self.echo_decay,
                self.volume
            )
        total_samples = int(self.sample_rate * float(duration_sec))
        chunk_size = 4096
        rec_phase = 0.0
        rec_lfo = 0.0
        rec_delay_buf = np.zeros(self.max_delay_samples, dtype=np.float32)
        rec_write_idx = 0

        chunks = []
        remaining = total_samples
        while remaining > 0:
            step = min(chunk_size, remaining)
            raw, rec_phase, rec_lfo, rec_write_idx = self._synthesize_block(
                step,
                rec_phase,
                rec_lfo,
                rec_delay_buf,
                rec_write_idx,
                params
            )
            chunks.append(raw)
            remaining -= step
        return b"".join(chunks)

    def _stream_loop(self):
        chunk_size = 2048
        while self.running and self.process and self.process.poll() is None:
            try:
                raw_bytes = self._generate_chunk(chunk_size)
                self.process.stdin.write(raw_bytes)
                self.process.stdin.flush()
            except Exception:
                break

    def start(self):
        if self.running:
            return
        self.delay_buffer.fill(0.0)
        self.write_index = 0
        self.phase = 0.0
        self.lfo_phase = 0.0

        if shutil.which("pw-cat"):
            cmd = [
                "pw-cat", "--playback", "--raw",
                f"--rate={self.sample_rate}",
                "--channels=1", "--format=s16", "-"
            ]
        else:
            cmd = [
                "aplay", "-q", "-t", "raw", "-f", "S16_LE",
                "-r", str(self.sample_rate), "-c", "1"
            ]

        self.process = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stderr=subprocess.DEVNULL
        )
        self.running = True
        self.thread = threading.Thread(target=self._stream_loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.process:
            try:
                if self.process.stdin:
                    self.process.stdin.close()
                self.process.terminate()
                self.process.wait(timeout=1.0)
            except Exception:
                pass
            self.process = None


class EchoSirenProPlusWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="Echo Ses Yankısı ve Siren Sesi Pro Plus")
        self.set_default_size(800, 620)
        self.set_border_width(14)

        self.engine = AudioEngine()
        self.profiles = self.load_profiles()

        main_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        main_paned.set_wide_handle(True)
        self.add(main_paned)

        left_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        left_box.set_size_request(260, -1)
        left_box.set_margin_end(10)

        lbl_profiles = Gtk.Label(label="Kayıtlı Siren ve Yankı Profilleri")
        lbl_profiles.set_xalign(0)
        left_box.pack_start(lbl_profiles, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_vexpand(True)

        self.profile_store = Gtk.ListStore(str)
        self.profile_view = Gtk.TreeView(model=self.profile_store)
        self.profile_view.get_accessible().set_name("Kayıtlı Profiller Listesi")
        renderer = Gtk.CellRendererText()
        column = Gtk.TreeViewColumn("Profil Adı", renderer, text=0)
        self.profile_view.append_column(column)
        self.profile_view.get_selection().connect("changed", self.on_profile_selected)
        scrolled.add(self.profile_view)
        left_box.pack_start(scrolled, True, True, 0)

        profile_btn_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        self.entry_profile_name = Gtk.Entry()
        self.entry_profile_name.set_placeholder_text("Yeni profil adını giriniz")
        self.entry_profile_name.get_accessible().set_name("Yeni Profil Adı Giriş Alanı")
        profile_btn_box.pack_start(self.entry_profile_name, False, False, 0)

        btn_save_profile = Gtk.Button(label="Yeni Profil Olarak Kaydet")
        btn_save_profile.get_accessible().set_name("Mevcut Ayarları Yeni Profil Olarak Kaydet")
        btn_save_profile.connect("clicked", self.on_save_new_profile)
        profile_btn_box.pack_start(btn_save_profile, False, False, 0)

        btn_update_profile = Gtk.Button(label="Seçili Profili Güncelle")
        btn_update_profile.get_accessible().set_name("Seçili Profili Mevcut Ayarlarla Güncelle")
        btn_update_profile.connect("clicked", self.on_update_profile)
        profile_btn_box.pack_start(btn_update_profile, False, False, 0)

        btn_delete_profile = Gtk.Button(label="Seçili Profili Sil")
        btn_delete_profile.get_accessible().set_name("Seçili Profili Listeden Sil")
        btn_delete_profile.connect("clicked", self.on_delete_profile)
        profile_btn_box.pack_start(btn_delete_profile, False, False, 0)

        left_box.pack_start(profile_btn_box, False, False, 0)
        main_paned.pack1(left_box, False, False)

        right_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        right_box.set_margin_start(10)

        grid = Gtk.Grid()
        grid.set_row_spacing(10)
        grid.set_column_spacing(12)

        lbl_mode = Gtk.Label(label="Siren Çalışma Modu:")
        lbl_mode.set_xalign(0)
        self.combo_mode = Gtk.ComboBoxText()
        self.combo_mode.get_accessible().set_name("Siren Çalışma Modu Seçimi")
        for m in SIREN_MODES:
            self.combo_mode.append_text(m)
        self.combo_mode.set_active(0)
        self.combo_mode.connect("changed", self.on_param_changed)
        grid.attach(lbl_mode, 0, 0, 1, 1)
        grid.attach(self.combo_mode, 1, 0, 1, 1)

        lbl_min = Gtk.Label(label="Alt Frekans Sınırı (Hz):")
        lbl_min.set_xalign(0)
        self.spin_min_freq = Gtk.SpinButton.new_with_range(100.0, 2000.0, 10.0)
        self.spin_min_freq.set_value(450.0)
        self.spin_min_freq.get_accessible().set_name("Alt Frekans Sınırı Hertz")
        self.spin_min_freq.connect("value-changed", self.on_param_changed)
        grid.attach(lbl_min, 0, 1, 1, 1)
        grid.attach(self.spin_min_freq, 1, 1, 1, 1)

        lbl_max = Gtk.Label(label="Üst Frekans Sınırı (Hz):")
        lbl_max.set_xalign(0)
        self.spin_max_freq = Gtk.SpinButton.new_with_range(300.0, 5000.0, 10.0)
        self.spin_max_freq.set_value(1150.0)
        self.spin_max_freq.get_accessible().set_name("Üst Frekans Sınırı Hertz")
        self.spin_max_freq.connect("value-changed", self.on_param_changed)
        grid.attach(lbl_max, 0, 2, 1, 1)
        grid.attach(self.spin_max_freq, 1, 2, 1, 1)

        lbl_speed = Gtk.Label(label="Yükselme ve Alçalma Hızı (Hz):")
        lbl_speed.set_xalign(0)
        self.spin_speed = Gtk.SpinButton.new_with_range(0.05, 10.0, 0.05)
        self.spin_speed.set_digits(2)
        self.spin_speed.set_value(0.40)
        self.spin_speed.get_accessible().set_name("Siren Yükselme ve Alçalma Hızı")
        self.spin_speed.connect("value-changed", self.on_param_changed)
        grid.attach(lbl_speed, 0, 3, 1, 1)
        grid.attach(self.spin_speed, 1, 3, 1, 1)

        lbl_echo_type = Gtk.Label(label="Ses Yankı Türü:")
        lbl_echo_type.set_xalign(0)
        self.combo_echo = Gtk.ComboBoxText()
        self.combo_echo.get_accessible().set_name("Ses Yankı Türü Seçimi")
        for e in ECHO_PRESETS.keys():
            self.combo_echo.append_text(e)
        self.combo_echo.set_active(3)
        self.combo_echo.connect("changed", self.on_echo_preset_changed)
        grid.attach(lbl_echo_type, 0, 4, 1, 1)
        grid.attach(self.combo_echo, 1, 4, 1, 1)

        lbl_delay = Gtk.Label(label="Yankı Gecikme Süresi (Saniye):")
        lbl_delay.set_xalign(0)
        self.spin_delay = Gtk.SpinButton.new_with_range(0.0, 1.8, 0.02)
        self.spin_delay.set_digits(2)
        self.spin_delay.set_value(0.38)
        self.spin_delay.get_accessible().set_name("Yankı Gecikme Süresi Saniye")
        self.spin_delay.connect("value-changed", self.on_param_changed)
        grid.attach(lbl_delay, 0, 5, 1, 1)
        grid.attach(self.spin_delay, 1, 5, 1, 1)

        lbl_decay = Gtk.Label(label="Yankı Sönümleme Oranı:")
        lbl_decay.set_xalign(0)
        self.spin_decay = Gtk.SpinButton.new_with_range(0.0, 0.90, 0.05)
        self.spin_decay.set_digits(2)
        self.spin_decay.set_value(0.55)
        self.spin_decay.get_accessible().set_name("Yankı Sönümleme Oranı")
        self.spin_decay.connect("value-changed", self.on_param_changed)
        grid.attach(lbl_decay, 0, 6, 1, 1)
        grid.attach(self.spin_decay, 1, 6, 1, 1)

        lbl_vol = Gtk.Label(label="Ana Çıkış Ses Seviyesi:")
        lbl_vol.set_xalign(0)
        self.spin_volume = Gtk.SpinButton.new_with_range(0.05, 1.0, 0.05)
        self.spin_volume.set_digits(2)
        self.spin_volume.set_value(0.80)
        self.spin_volume.get_accessible().set_name("Ana Çıkış Ses Seviyesi")
        self.spin_volume.connect("value-changed", self.on_param_changed)
        grid.attach(lbl_vol, 0, 7, 1, 1)
        grid.attach(self.spin_volume, 1, 7, 1, 1)

        lbl_rec_dur = Gtk.Label(label="Dosya Kayıt Süresi (Saniye):")
        lbl_rec_dur.set_xalign(0)
        self.spin_rec_duration = Gtk.SpinButton.new_with_range(1, 300, 1)
        self.spin_rec_duration.set_value(10)
        self.spin_rec_duration.get_accessible().set_name("Ses Dosyası Kayıt Süresi Saniye")
        grid.attach(lbl_rec_dur, 0, 8, 1, 1)
        grid.attach(self.spin_rec_duration, 1, 8, 1, 1)

        right_box.pack_start(grid, False, False, 0)

        control_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        control_box.set_margin_top(12)

        self.btn_start = Gtk.Button(label="Siren Sistemini Başlat")
        self.btn_start.get_accessible().set_name("Siren Sistemini Başlat")
        self.btn_start.connect("clicked", self.on_start_clicked)
        control_box.pack_start(self.btn_start, True, True, 0)

        self.btn_stop = Gtk.Button(label="Siren Sistemini Durdur")
        self.btn_stop.get_accessible().set_name("Siren Sistemini Durdur")
        self.btn_stop.set_sensitive(False)
        self.btn_stop.connect("clicked", self.on_stop_clicked)
        control_box.pack_start(self.btn_stop, True, True, 0)

        right_box.pack_start(control_box, False, False, 0)

        export_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        export_box.set_margin_top(6)

        self.btn_export_wav = Gtk.Button(label="WAV Dosyası Olarak Kaydet")
        self.btn_export_wav.get_accessible().set_name("Mevcut Siren Ayarını WAV Ses Dosyası Olarak Kaydet")
        self.btn_export_wav.connect("clicked", self.on_export_wav_clicked)
        export_box.pack_start(self.btn_export_wav, True, True, 0)

        self.btn_export_mp3 = Gtk.Button(label="MP3 Dosyası Olarak Kaydet")
        self.btn_export_mp3.get_accessible().set_name("Mevcut Siren Ayarını MP3 Ses Dosyası Olarak Kaydet")
        self.btn_export_mp3.connect("clicked", self.on_export_mp3_clicked)
        export_box.pack_start(self.btn_export_mp3, True, True, 0)

        right_box.pack_start(export_box, False, False, 0)

        self.status_bar = Gtk.Statusbar()
        self.status_context = self.status_bar.get_context_id("durum")
        self.status_bar.push(self.status_context, "Sistem hazır. Bir profil seçebilir veya ayarları yapılandırabilirsiniz.")
        right_box.pack_end(self.status_bar, False, False, 0)

        main_paned.pack2(right_box, True, False)

        self.refresh_profile_list()
        if len(self.profiles) > 0:
            self.profile_view.set_cursor(Gtk.TreePath(0))

        self.connect("destroy", self.on_window_destroy)

    def load_profiles(self):
        if os.path.exists(CONFIG_FILE):
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list) and len(data) > 0:
                        return data
            except Exception:
                pass
        return [dict(p) for p in DEFAULT_PROFILES]

    def save_profiles_to_disk(self):
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.profiles, f, ensure_ascii=False, indent=2)
        except Exception as e:
            self.set_status(f"Profil kayıt hatası: {e}")

    def refresh_profile_list(self):
        self.profile_store.clear()
        for prof in self.profiles:
            self.profile_store.append([prof["name"]])

    def set_status(self, message):
        self.status_bar.pop(self.status_context)
        self.status_bar.push(self.status_context, message)

    def on_echo_preset_changed(self, combo):
        echo_name = combo.get_active_text()
        if echo_name in ECHO_PRESETS and echo_name != "Özel Yankı Ayarı":
            delay, decay = ECHO_PRESETS[echo_name]
            self.spin_delay.set_value(delay)
            self.spin_decay.set_value(decay)
        self.on_param_changed(None)

    def on_param_changed(self, widget):
        mode = self.combo_mode.get_active_text() or SIREN_MODES[0]
        min_f = self.spin_min_freq.get_value()
        max_f = self.spin_max_freq.get_value()
        if max_f <= min_f:
            max_f = min_f + 50.0
            self.spin_max_freq.set_value(max_f)
        speed = self.spin_speed.get_value()
        delay = self.spin_delay.get_value()
        decay = self.spin_decay.get_value()
        vol = self.spin_volume.get_value()
        self.engine.update_params(mode, min_f, max_f, speed, delay, decay, vol)

    def on_profile_selected(self, selection):
        model, treeiter = selection.get_selected()
        if treeiter is not None:
            idx = model.get_path(treeiter).get_indices()[0]
            prof = self.profiles[idx]

            if prof["mode"] in SIREN_MODES:
                self.combo_mode.set_active(SIREN_MODES.index(prof["mode"]))

            self.spin_min_freq.set_value(prof["min_freq"])
            self.spin_max_freq.set_value(prof["max_freq"])
            self.spin_speed.set_value(prof["speed"])

            echo_keys = list(ECHO_PRESETS.keys())
            if prof.get("echo_type") in echo_keys:
                self.combo_echo.set_active(echo_keys.index(prof["echo_type"]))
            else:
                self.combo_echo.set_active(echo_keys.index("Özel Yankı Ayarı"))

            self.spin_delay.set_value(prof["echo_delay"])
            self.spin_decay.set_value(prof["echo_decay"])
            self.spin_volume.set_value(prof["volume"])
            self.on_param_changed(None)
            self.set_status(f"Profil yüklendi: {prof['name']}")

    def get_current_settings_dict(self, name):
        return {
            "name": name,
            "mode": self.combo_mode.get_active_text() or SIREN_MODES[0],
            "min_freq": self.spin_min_freq.get_value(),
            "max_freq": self.spin_max_freq.get_value(),
            "speed": self.spin_speed.get_value(),
            "echo_type": self.combo_echo.get_active_text() or "Özel Yankı Ayarı",
            "echo_delay": self.spin_delay.get_value(),
            "echo_decay": self.spin_decay.get_value(),
            "volume": self.spin_volume.get_value()
        }

    def on_save_new_profile(self, button):
        name = self.entry_profile_name.get_text().strip()
        if not name:
            self.set_status("Lütfen yeni profil için geçerli bir ad giriniz.")
            self.entry_profile_name.grab_focus()
            return

        new_prof = self.get_current_settings_dict(name)
        self.profiles.append(new_prof)
        self.save_profiles_to_disk()
        self.refresh_profile_list()
        self.entry_profile_name.set_text("")
        self.profile_view.set_cursor(Gtk.TreePath(len(self.profiles) - 1))
        self.set_status(f"Yeni profil kaydedildi: {name}")

    def on_update_profile(self, button):
        selection = self.profile_view.get_selection()
        model, treeiter = selection.get_selected()
        if treeiter is None:
            self.set_status("Güncellemek için listeden bir profil seçiniz.")
            return
        idx = model.get_path(treeiter).get_indices()[0]
        current_name = self.profiles[idx]["name"]
        self.profiles[idx] = self.get_current_settings_dict(current_name)
        self.save_profiles_to_disk()
        self.set_status(f"Profil güncellendi: {current_name}")

    def on_delete_profile(self, button):
        selection = self.profile_view.get_selection()
        model, treeiter = selection.get_selected()
        if treeiter is None:
            self.set_status("Silmek için listeden bir profil seçiniz.")
            return
        if len(self.profiles) <= 1:
            self.set_status("Sistemde en az bir kayıtlı profil bulunmalıdır.")
            return
        idx = model.get_path(treeiter).get_indices()[0]
        deleted_name = self.profiles[idx]["name"]
        del self.profiles[idx]
        self.save_profiles_to_disk()
        self.refresh_profile_list()
        self.profile_view.set_cursor(Gtk.TreePath(0))
        self.set_status(f"Profil silindi: {deleted_name}")

    def _choose_save_path(self, default_ext, filter_name):
        dialog = Gtk.FileChooserDialog(
            title=f"{default_ext.upper()} Ses Dosyasını Kaydet",
            parent=self,
            action=Gtk.FileChooserAction.SAVE
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL,
            Gtk.STOCK_SAVE, Gtk.ResponseType.OK
        )
        dialog.set_do_overwrite_confirmation(True)
        dialog.set_current_name(f"siren_kaydi.{default_ext}")

        file_filter = Gtk.FileFilter()
        file_filter.set_name(filter_name)
        file_filter.add_pattern(f"*.{default_ext}")
        dialog.add_filter(file_filter)

        response = dialog.run()
        file_path = dialog.get_filename() if response == Gtk.ResponseType.OK else None
        dialog.destroy()

        if file_path and not file_path.lower().endswith(f".{default_ext}"):
            file_path += f".{default_ext}"
        return file_path

    def _write_wav_file(self, path, pcm_bytes):
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.engine.sample_rate)
            wf.writeframes(pcm_bytes)

    def on_export_wav_clicked(self, button):
        self.on_param_changed(None)
        file_path = self._choose_save_path("wav", "WAV Ses Dosyaları (*.wav)")
        if not file_path:
            return
        try:
            duration = self.spin_rec_duration.get_value()
            pcm_bytes = self.engine.render_to_pcm(duration)
            self._write_wav_file(file_path, pcm_bytes)
            self.set_status(f"WAV ses dosyası kaydedildi: {file_path}")
        except Exception as e:
            self.set_status(f"WAV kayıt hatası: {e}")

    def on_export_mp3_clicked(self, button):
        if not shutil.which("ffmpeg"):
            self.set_status("MP3 kaydı için sistemde ffmpeg paketi kurulu olmalıdır.")
            return
        self.on_param_changed(None)
        file_path = self._choose_save_path("mp3", "MP3 Ses Dosyaları (*.mp3)")
        if not file_path:
            return
        temp_wav = None
        try:
            duration = self.spin_rec_duration.get_value()
            pcm_bytes = self.engine.render_to_pcm(duration)
            fd, temp_wav = tempfile.mkstemp(suffix=".wav")
            os.close(fd)
            self._write_wav_file(temp_wav, pcm_bytes)
            subprocess.run(
                ["ffmpeg", "-y", "-i", temp_wav, "-codec:a", "libmp3lame", "-b:a", "192k", file_path],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            self.set_status(f"MP3 ses dosyası kaydedildi: {file_path}")
        except Exception as e:
            self.set_status(f"MP3 kayıt hatası: {e}")
        finally:
            if temp_wav and os.path.exists(temp_wav):
                os.remove(temp_wav)

    def on_start_clicked(self, button):
        try:
            self.on_param_changed(None)
            self.engine.start()
            self.btn_start.set_sensitive(False)
            self.btn_stop.set_sensitive(True)
            self.set_status("Siren ve yankı motoru aktif.")
        except Exception as e:
            self.set_status(f"Ses aygıtı başlatılamadı: {e}")

    def on_stop_clicked(self, button):
        self.engine.stop()
        self.btn_start.set_sensitive(True)
        self.btn_stop.set_sensitive(False)
        self.set_status("Siren ve yankı motoru durduruldu.")

    def on_window_destroy(self, widget):
        self.engine.stop()
        Gtk.main_quit()


if __name__ == "__main__":
    win = EchoSirenProPlusWindow()
    win.show_all()
    Gtk.main()
