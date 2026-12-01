"""The 2026-12 preset review, as one reviewable step applied to every preset after preset_pitch.py.

What the user heard on the MPC: envelopes far too short (a step sequencer's short gates chop every note: most basses
released in 15 to 40 ms), basses that do not sound like basses (they played the key's own pitch, so the middle of the
keyboard sat barely lower than a pad), and many presets written before the modulation sources existed.

1. Basses sound one octave below the key (BASS_DOWN, applied in preset_pitch.true_to_note with the cutoff following).
2. Envelope floors per type (FLOORS): release long enough to end a note instead of cutting it, and plucky basses keep a
   body through an eighth note. Only where the amp envelope is in use (VCA ENV, or an oscillator routed to it): VCA ON
   ignores RELEASE. The filter's MOD envelope never releases faster than the amp.
3. Performance modulation where a preset had none: the mod wheel, key pressure (the Key 37 sends channel pressure)
   and, for the long sounds, a slow movement. Added only when the preset does not already use that source, into free
   cords, never over a cord a preset set. Per preset exceptions are in KEEP and EXTRA.
Times: DECAY and RELEASE are 0.004 s x 2500^(knob/100) to -60 dB (dsp_bits.h)."""
import math

BASS_DOWN = 12   # semitones


def knob(seconds):
    return round(100 * math.log(seconds / 0.004) / math.log(2500), 1)


def seconds(k):
    return 0.004 * 2500 ** (k / 100)


# type -> (minimum release s, minimum decay s for a sound that falls to a low sustain, minimum sustain for those)
FLOORS = {
    "Bass": (0.18, 1.0, 0.25),
    "Lead": (0.22, 0.5, None),
    "Keys": (0.40, 0.5, None),
    "Pluck": (0.35, 0.6, None),
    "Sequence": (0.12, 0.25, None),
    "Pad": (0.9, None, None),
    "Drone": (0.9, None, None),
    "Texture": (0.6, None, None),
}

# presets whose short envelope or missing modulation is the point
KEEP = {
    "Gated Offbeat Bass": {"env"},   # the clock gates it: a long release would smear the offbeat
}
BASS_FILTER_DECAY = 0.4   # s: a bass's filter envelope (MOD) may pluck, but not snap shut within an eighth

# hand-picked additions after listening through the renders (name -> parameter overrides)
EXTRA = {}

SLOW = 26          # LFO 2 rate knob: about 0.15 Hz
VIB_RATE = 62      # LFO rate knob: about 6.5 Hz


def _sources(v):
    return {v["c%d_src" % n] for n in range(1, 13) if v["c%d_src" % n] != "OFF" and v["c%d_dst" % n] != "OFF"}


def _free_cord(v):
    for n in range(1, 13):
        if v["c%d_src" % n] == "OFF" or v["c%d_dst" % n] == "OFF":
            return n
    return None


def _cord(v, src, dst, amt):
    n = _free_cord(v)
    if n is None:
        return False
    v["c%d_src" % n], v["c%d_dst" % n], v["c%d_amt" % n] = src, dst, amt
    return True


def _amp_env_used(v):
    if v["vca_mode"] == "ENV":
        return True
    return any(v["o%d_on" % n] == "ON" and v["o%d_amp" % n] == "ENV" for n in (1, 2, 3))


def _lfo1_used(v, src):
    if v["f_src"] == "LFO" and abs(v["f_mod"]) > 3: return True
    if "LFO" in src or v["vibrato"] > 0: return True
    return any(v["o%d_on" % n] == "ON" and v["o%d_cv_src" % n] == "LFO" and (abs(v["o%d_timbre_mod" % n]) > 2 or abs(v["o%d_morph_mod" % n]) > 2)
               for n in (1, 2, 3))


def _lfo2_used(v, src):
    if v["f_src"] == "LFO 2" and abs(v["f_mod"]) > 3: return True
    if "LFO 2" in src: return True
    return any(v["o%d_on" % n] == "ON" and v["o%d_cv_src" % n] == "LFO 2" and (abs(v["o%d_timbre_mod" % n]) > 2 or abs(v["o%d_morph_mod" % n]) > 2)
               for n in (1, 2, 3))


def _moving(v, src):
    if src & {"LFO", "LFO 2", "RANDOM", "NOISE"} or any(s.startswith(("TIDES", "CLOCK")) for s in src): return True
    if v["f_src"] != "ENV" and abs(v["f_mod"]) > 3: return True
    return _lfo1_used(v, src) or _lfo2_used(v, src)


def _brightness_dest(v):
    """Where 'brighter' lives: the filter, unless it is wide open (Elements, open drums), then the timbre."""
    if v["o1_type"] == "ELEMENTS": return "E BRIGHT"
    if v["f_mode"] == "LP" and v["cutoff"] >= 95: return "O1 TIMBRE"
    return "CUTOFF"


def envelopes(name, type_, v):
    if type_ not in FLOORS or "env" in KEEP.get(name, ()) or not _amp_env_used(v):
        return
    rel, dec, sus = FLOORS[type_]
    v["release"] = max(v["release"], knob(rel))
    if dec and v["sustain"] < 50 and "decay" not in KEEP.get(name, ()):
        v["decay"] = max(v["decay"], knob(dec))
        if sus: v["sustain"] = max(v["sustain"], round(sus * 100))
    if type_ == "Bass" and v["f_src"] == "ENV" and abs(v["f_mod"]) > 3 and v["m_sustain"] < 30:
        v["m_decay"] = max(v["m_decay"], knob(BASS_FILTER_DECAY))
    if v["f_src"] == "ENV" and abs(v["f_mod"]) > 3:
        v["m_release"] = max(v["m_release"], v["release"])


def modulation(name, type_, v):
    if type_ in ("Perc", "Init"):
        return
    src = _sources(v)
    bright = _brightness_dest(v)
    wheel = v["wheel_lfo"] > 0 or "WHEEL" in src
    pressure = v["at_cutoff"] != 0 or v["at_morph"] != 0 or v["at_lfo"] > 0 or "AFTERTOUCH" in src
    vibrato_ok = not _lfo1_used(v, src) and type_ in ("Lead", "Keys", "Pluck", "Pad")
    if not wheel:
        if vibrato_ok:   # the classic: the wheel brings in vibrato
            v.update(vibrato=18 if type_ == "Lead" else 14, lfo_rate=VIB_RATE, lfo_shape="TRI", lfo_sync="OFF", lfo_retrig="OFF", wheel_lfo=100)
        else:
            _cord(v, "WHEEL", bright, 35 if bright == "CUTOFF" else 40)
    if not pressure:
        if type_ == "Lead" and v["wheel_lfo"] == 100 and v["vibrato"] > 0:
            v["at_lfo"] = 60   # pressing in adds vibrato too
        elif bright == "CUTOFF":
            v["at_cutoff"] = {"Bass": 18, "Lead": 20, "Pad": 15, "Drone": 15, "Texture": 15}.get(type_, 12)
        else:
            _cord(v, "AFTERTOUCH", bright, 25)
    if type_ == "Bass":
        v["vel_filt"] = max(v["vel_filt"], 25)
    if type_ in ("Pad", "Drone", "Texture") and not _moving(v, src) and not _lfo2_used(v, src):
        if _cord(v, "LFO 2", bright, 6 if bright == "CUTOFF" else 10):
            v.update(lfo2_rate=SLOW, lfo2_shape="TRI", lfo2_sync="OFF", lfo2_retrig="OFF")


SUB_LEVEL = 80        # the sub's oscillator LEVEL at least (LEVEL is squared: 45 was 14 dB under the main oscillator)
SUB_LEVEL_NAMED = 95  # presets called "... Sub": the sub is the sound


def bass_sub(name, type_, v):
    """The sub (the lowest oscillator that is not just colour) sits exactly one octave below the key, and is loud enough
    to carry the low end. Presets written low already were dropped a second octave by BASS_DOWN: this brings them back."""
    if type_ != "Bass" or v["o1_type"] == "ELEMENTS":
        return
    from preset_pitch import _split
    on = [n for n in (1, 2, 3) if v["o%d_on" % n] == "ON" and v["o%d_level" % n] > 0]
    if not on:
        return
    pitch = lambda n: v["o%d_oct" % n] * 12 + v["o%d_semi" % n]
    top = max(v["o%d_level" % n] for n in on)
    heard = [n for n in on if v["o%d_level" % n] >= 0.42 * top]   # more than 15 dB down is colour, not the note
    sub = min(heard, key=pitch)
    move = -BASS_DOWN - pitch(sub)
    if move:
        for n in (1, 2, 3):
            if v["o%d_on" % n] == "ON":
                v["o%d_oct" % n], v["o%d_semi" % n] = _split(pitch(n) + move, v["o%d_semi" % n])
        v["cutoff"] = round(min(100, max(0, v["cutoff"] + v["keytrack"] / 100 * move / 12 * 10)), 1)
    if len(on) > 1 and pitch(sub) < max(pitch(n) for n in on):
        floor = SUB_LEVEL_NAMED if name.endswith("Sub") or " Sub " in name else SUB_LEVEL
        v["o%d_level" % sub] = max(v["o%d_level" % sub], floor)


def rework(name, type_, v):
    bass_sub(name, type_, v)
    envelopes(name, type_, v)
    modulation(name, type_, v)
    v.update(EXTRA.get(name, {}))
